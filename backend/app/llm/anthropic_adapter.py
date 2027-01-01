"""The ONLY module that imports the Anthropic SDK (architecture.md §13.1).

Responsibilities: streaming persona calls with prompt caching, small
structured-output utility calls (router/guardrails), timeouts, usage capture.
Retries for non-streaming calls come from the SDK (max_retries); streaming
calls are never blind-retried mid-stream — the turn fails cleanly and the
client may resend under the same turn_id (architecture.md §10).
"""

import json
from collections.abc import AsyncIterator
from typing import Any

import anthropic
from anthropic.types import MessageParam, TextBlockParam

from app.core.errors import UpstreamUnavailable
from app.core.logging import get_logger
from app.llm.breaker import CircuitBreaker
from app.llm.types import ChatRequest, JsonRequest, JsonResult, StreamEnd, TokenUsage

log = get_logger(__name__)

_STREAM_TIMEOUT_SECONDS = 120.0
_UTILITY_TIMEOUT_SECONDS = 8.0


def _usage_from(raw: Any) -> TokenUsage:
    return TokenUsage(
        input_tokens=getattr(raw, "input_tokens", 0) or 0,
        output_tokens=getattr(raw, "output_tokens", 0) or 0,
        cache_read_tokens=getattr(raw, "cache_read_input_tokens", 0) or 0,
        cache_write_tokens=getattr(raw, "cache_creation_input_tokens", 0) or 0,
    )


def _thinking_and_output_config(model: str, effort: str | None) -> dict[str, Any]:
    """Per-model param shaping.

    Haiku 4.5: no thinking unless explicitly budgeted (we never do); no effort.
    Sonnet 5 / Opus 4.8: omitting `thinking` runs adaptive — for the fast
    conversational path (effort=None) we explicitly disable it; with an effort
    configured we run adaptive + output_config.effort.
    """
    params: dict[str, Any] = {}
    if model.startswith("claude-haiku"):
        return params
    if effort is None:
        params["thinking"] = {"type": "disabled"}
    else:
        params["thinking"] = {"type": "adaptive"}
        params["output_config"] = {"effort": effort}
    return params


class AnthropicAdapter:
    def __init__(self, api_key: str, breaker: CircuitBreaker | None = None) -> None:
        self._client = anthropic.AsyncAnthropic(api_key=api_key, max_retries=2)
        self._breaker = breaker or CircuitBreaker()

    async def close(self) -> None:
        await self._client.close()

    async def stream_chat(self, request: ChatRequest) -> AsyncIterator[str | StreamEnd]:
        """Yields text deltas, then exactly one StreamEnd."""
        system: list[TextBlockParam] = [{"type": "text", "text": request.system}]
        if request.cache_system:
            system[-1]["cache_control"] = {"type": "ephemeral"}

        messages: list[MessageParam] = [
            {"role": m.role, "content": m.content}  # type: ignore[typeddict-item]
            for m in request.messages
        ]
        # Multi-turn cache pattern: breakpoint on the most recent turn so the
        # next request reuses the whole prior conversation prefix.
        if request.cache_system and messages:
            last = messages[-1]
            last["content"] = [
                {
                    "type": "text",
                    "text": str(last["content"]),
                    "cache_control": {"type": "ephemeral"},
                }
            ]

        extra = _thinking_and_output_config(request.model, request.effort)
        usage = TokenUsage()
        self._breaker.before_call()
        try:
            async with self._client.messages.stream(
                model=request.model,
                max_tokens=request.max_tokens,
                system=system,
                messages=messages,
                timeout=_STREAM_TIMEOUT_SECONDS,
                **extra,
            ) as stream:
                async for event in stream:
                    if event.type == "content_block_delta" and event.delta.type == "text_delta":
                        yield event.delta.text
                final = await stream.get_final_message()
                usage = _usage_from(final.usage)
                self._breaker.record_success()
                yield StreamEnd(stop_reason=final.stop_reason or "end_turn", usage=usage)
        except anthropic.APIError as exc:
            self._breaker.record_failure()
            log.warning("anthropic_stream_failed", model=request.model, error=str(exc))
            raise UpstreamUnavailable(f"anthropic stream failed: {exc}") from exc

    async def complete_json(self, request: JsonRequest) -> JsonResult:
        """Structured-output utility call — router and guardrail verdicts."""
        self._breaker.before_call()
        try:
            response = await self._client.messages.create(
                model=request.model,
                max_tokens=request.max_tokens,
                system=request.system,
                messages=[{"role": "user", "content": request.user_content}],
                output_config={"format": {"type": "json_schema", "schema": request.schema}},
                timeout=_UTILITY_TIMEOUT_SECONDS,
            )
        except anthropic.APIError as exc:
            self._breaker.record_failure()
            log.warning("anthropic_json_failed", model=request.model, error=str(exc))
            raise UpstreamUnavailable(f"anthropic utility call failed: {exc}") from exc

        self._breaker.record_success()
        text = next((b.text for b in response.content if b.type == "text"), "{}")
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise UpstreamUnavailable("utility call returned non-JSON") from exc
        if not isinstance(data, dict):
            raise UpstreamUnavailable("utility call returned non-object JSON")
        return JsonResult(data=data, usage=_usage_from(response.usage))
