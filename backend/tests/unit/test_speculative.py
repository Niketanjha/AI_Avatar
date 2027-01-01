"""SpeculativeReply: a model stream started early must hand its output over
in order once read, and vanish without a trace when cancelled."""

import asyncio
from collections.abc import AsyncIterator

import pytest

from app.core.errors import UpstreamUnavailable
from app.graph.speculative import SpeculativeReply
from app.llm.types import StreamEnd, TokenUsage

_END = StreamEnd(stop_reason="end_turn", usage=TokenUsage(input_tokens=3, output_tokens=2))


async def _scripted(deltas: list[str]) -> AsyncIterator[str | StreamEnd]:
    for delta in deltas:
        yield delta
    yield _END


async def test_items_replay_in_order_then_end() -> None:
    reply = SpeculativeReply("companion", "model-a", _scripted(["Hel", "lo ", "there."]))
    await asyncio.sleep(0)  # let the pump run ahead of the reader
    items = [item async for item in reply.items()]
    assert items == ["Hel", "lo ", "there.", _END]
    assert reply.consumed is True
    assert reply.first_item_at is not None and reply.first_item_at >= reply.started_at


async def test_reader_follows_a_stream_that_is_still_producing() -> None:
    release = asyncio.Event()

    async def slow() -> AsyncIterator[str | StreamEnd]:
        yield "first "
        await release.wait()
        yield "second."
        yield _END

    reply = SpeculativeReply("companion", "model-a", slow())
    seen: list[str | StreamEnd] = []

    async def read() -> None:
        async for item in reply.items():
            seen.append(item)

    reader = asyncio.create_task(read())
    await asyncio.sleep(0.01)
    assert seen == ["first "]  # buffered part delivered, rest not produced yet
    release.set()
    await reader
    assert seen == ["first ", "second.", _END]


async def test_cancel_closes_the_underlying_stream_and_is_idempotent() -> None:
    closed = asyncio.Event()

    async def endless() -> AsyncIterator[str | StreamEnd]:
        try:
            yield "secret words the user must never hear"
            await asyncio.Event().wait()
        finally:
            closed.set()

    reply = SpeculativeReply("companion", "model-a", endless())
    await asyncio.sleep(0.01)
    await reply.cancel()
    assert closed.is_set(), "the model stream must be shut, not left running"
    assert reply.consumed is False
    await reply.cancel()  # second call is a no-op


async def test_cancel_after_natural_end_is_a_no_op() -> None:
    reply = SpeculativeReply("companion", "model-a", _scripted(["Hi."]))
    assert [item async for item in reply.items()] == ["Hi.", _END]
    await reply.cancel()


async def test_stream_failure_reaches_the_reader() -> None:
    async def failing() -> AsyncIterator[str | StreamEnd]:
        yield "partial "
        raise UpstreamUnavailable("boom")

    reply = SpeculativeReply("companion", "model-a", failing())
    seen: list[str | StreamEnd] = []
    with pytest.raises(UpstreamUnavailable):
        async for item in reply.items():
            seen.append(item)
    assert seen == ["partial "]


def test_matches_is_exact_on_persona_and_model() -> None:
    async def run() -> None:
        reply = SpeculativeReply("companion", "model-a", _scripted([]))
        assert reply.matches("companion", "model-a")
        assert not reply.matches("counsellor", "model-a")
        assert not reply.matches("companion", "model-b")
        await reply.cancel()

    asyncio.run(run())
