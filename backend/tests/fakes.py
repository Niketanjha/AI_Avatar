"""Test doubles at OUR interface boundaries (ai-workflow-rules: never mock the
Anthropic SDK directly)."""

import time
from collections.abc import AsyncIterator
from typing import Any

from app.llm.types import ChatRequest, JsonRequest, JsonResult, StreamEnd, TokenUsage


class FakeRedis:
    """Minimal in-memory stand-in for redis.asyncio.Redis (decode_responses)."""

    def __init__(self) -> None:
        self._data: dict[str, str] = {}
        self._expiry: dict[str, float] = {}

    def _alive(self, key: str) -> bool:
        exp = self._expiry.get(key)
        if exp is not None and exp <= time.monotonic():
            self._data.pop(key, None)
            self._expiry.pop(key, None)
            return False
        return key in self._data

    async def get(self, key: str) -> str | None:
        return self._data.get(key) if self._alive(key) else None

    async def set(
        self, key: str, value: str, nx: bool = False, ex: int | None = None
    ) -> bool | None:
        if nx and self._alive(key):
            return None
        self._data[key] = value
        if ex is not None:
            self._expiry[key] = time.monotonic() + ex
        return True

    async def delete(self, key: str) -> int:
        existed = self._alive(key)
        self._data.pop(key, None)
        self._expiry.pop(key, None)
        return int(existed)

    async def incr(self, key: str) -> int:
        value = int(self._data.get(key, "0")) + 1 if self._alive(key) else 1
        self._data[key] = str(value)
        return value

    async def incrby(self, key: str, amount: int) -> int:
        value = (int(self._data.get(key, "0")) if self._alive(key) else 0) + amount
        self._data[key] = str(value)
        return value

    async def expire(self, key: str, seconds: int) -> bool:
        if self._alive(key):
            self._expiry[key] = time.monotonic() + seconds
            return True
        return False

    async def ping(self) -> bool:
        return True

    def pipeline(self) -> "FakePipeline":
        return FakePipeline(self)


class FakePipeline:
    def __init__(self, redis: FakeRedis) -> None:
        self._redis = redis
        self._ops: list[tuple[str, tuple[Any, ...]]] = []

    def incr(self, key: str) -> "FakePipeline":
        self._ops.append(("incr", (key,)))
        return self

    def incrby(self, key: str, amount: int) -> "FakePipeline":
        self._ops.append(("incrby", (key, amount)))
        return self

    def expire(self, key: str, seconds: int) -> "FakePipeline":
        self._ops.append(("expire", (key, seconds)))
        return self

    async def execute(self) -> list[Any]:
        results: list[Any] = []
        for name, args in self._ops:
            results.append(await getattr(self._redis, name)(*args))
        self._ops.clear()
        return results


class StubAdapter:
    """Scripted stand-in for AnthropicAdapter."""

    def __init__(
        self,
        deltas: list[str] | None = None,
        json_data: dict[str, object] | None = None,
        fail_stream: bool = False,
        fail_json: bool = False,
    ) -> None:
        self.deltas = deltas or []
        self.json_data = json_data or {}
        self.fail_stream = fail_stream
        self.fail_json = fail_json
        self.chat_requests: list[ChatRequest] = []
        self.json_requests: list[JsonRequest] = []

    async def stream_chat(self, request: ChatRequest) -> AsyncIterator[str | StreamEnd]:
        self.chat_requests.append(request)
        if self.fail_stream:
            from app.core.errors import UpstreamUnavailable

            raise UpstreamUnavailable("stubbed failure")
        for delta in self.deltas:
            yield delta
        yield StreamEnd(stop_reason="end_turn", usage=TokenUsage(input_tokens=10, output_tokens=5))

    async def complete_json(self, request: JsonRequest) -> JsonResult:
        self.json_requests.append(request)
        if self.fail_json:
            from app.core.errors import UpstreamUnavailable

            raise UpstreamUnavailable("stubbed failure")
        return JsonResult(data=dict(self.json_data), usage=TokenUsage(input_tokens=5, output_tokens=2))
