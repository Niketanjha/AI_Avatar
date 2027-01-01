"""Speculative persona start (architecture.md §3, invariant §13.2).

The input safety check and the persona model used to run one after the other,
so their delays added up before the first word. A SpeculativeReply lets the
persona model's stream start while the check is still running: a background
task drains the stream into a queue, and nothing in that queue leaves this
object until the gate has passed and the persona node starts reading it.

If the gate decides crisis or blocked, the reply is cancelled and whatever the
model produced is dropped unread — it is never emitted, stored, or
checkpointed. Anthropic still bills a cancelled call for what it had
generated, which is why the chat service flags it in the audit row.
"""

import asyncio
import time
from collections.abc import AsyncIterator

from app.llm.types import StreamEnd

_DONE = object()


class SpeculativeReply:
    def __init__(
        self, persona_id: str, model: str, stream: AsyncIterator[str | StreamEnd]
    ) -> None:
        self.persona_id = persona_id
        self.model = model
        self.started_at = time.monotonic()
        self.first_item_at: float | None = None
        self.consumed = False
        self._queue: asyncio.Queue[object] = asyncio.Queue()
        self._task = asyncio.create_task(self._pump(stream))

    def matches(self, persona_id: str, model: str) -> bool:
        return self.persona_id == persona_id and self.model == model

    async def _pump(self, stream: AsyncIterator[str | StreamEnd]) -> None:
        try:
            async for item in stream:
                if self.first_item_at is None:
                    self.first_item_at = time.monotonic()
                self._queue.put_nowait(item)
        except Exception as exc:
            # Handed to the reader, which treats it exactly as it would a
            # failure of a stream it had opened itself (fallback chain).
            self._queue.put_nowait(exc)
        finally:
            self._queue.put_nowait(_DONE)

    async def items(self) -> AsyncIterator[str | StreamEnd]:
        """Everything the model has produced so far, then the rest as it
        arrives. Call only once the input gate has passed."""
        self.consumed = True
        while True:
            item = await self._queue.get()
            if item is _DONE:
                return
            if isinstance(item, Exception):
                raise item
            assert isinstance(item, str | StreamEnd)
            yield item

    async def cancel(self) -> None:
        """Stop the model stream and drop what it produced. Safe to call more
        than once, and after the stream has finished."""
        if self._task.done():
            return
        self._task.cancel()
        # gather (not a bare await) so that a cancellation aimed at *our*
        # caller still propagates instead of being mistaken for the child's.
        await asyncio.gather(self._task, return_exceptions=True)
