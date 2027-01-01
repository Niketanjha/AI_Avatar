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
import httpx
from anthropic.types import MessageParam, TextBlockParam

from app.core.errors import ModelRefused, UpstreamUnavailable
from app.core.logging import get_logger
from app.llm.breaker import CircuitBreaker
from app.llm.types import (
    REFUSAL_STOP_REASON,
    ChatRequest,
    JsonRequest,
    JsonResult,
    StreamEnd,
    TokenUsage,
)

log = get_logger(__name__)

_STREAM_TIMEOUT_SECONDS = 120.0
_UTILITY_TIMEOUT_SECONDS = 8.0

# The SDK's own pool sizes (anthropic._constants); restated because overriding
# keepalive_expiry means building the limits object ourselves.
_MAX_CONNECTIONS = 1000
_MAX_KEEPALIVE_CONNECTIONS = 100


def _usage_from(raw: Any) -> TokenUsage:
    return TokenUsage(
        input_tokens=getattr(raw, "input_tokens", 0) or 0,
        output_tokens=getattr(raw, "output_tokens", 0) or 0,
        cache_read_tokens=getattr(raw, "cache_read_input_tokens", 0) or 0,
        cache_write_tokens=getattr(raw, "cache_creation_input_tokens", 0) or 0,
    )


def _thinking_and_output_config(model: str, effort: str | None) -> dict[str, Any]:
    """Per-model param shaping (Thinking configuration reference, checked
    2027-01-01).

    Haiku 4.5: thinking is off unless budgeted (we never do), and it rejects
    both `adaptive` and effort — send nothing.
    Sonnet 5 / Haiku 5.5 / Opus 4.8: on Sonnet 5 and Haiku 5.5 omitting
    `thinking` runs adaptive, which delays the first spoken word — for the fast
    conversational path (effort=None) we explicitly disable it; with an effort
    configured we run adaptive + output_config.effort. (Haiku 5.5 accepts
    `disabled` only at effort high or lower; with effort unset it runs at its
    default, medium.)
    """
    params: dict[str, Any] = {}
    if model.startswith("claude-haiku-4"):
        return params
    if effort is None:
        params["thinking"] = {"type": "disabled"}
    else:
        params["thinking"] = {"type": "adaptive"}
        params["output_config"] = {"effort": effort}
    return params


class AnthropicAdapter:
    def __init__(
        self,
        api_key: str,
        breaker: CircuitBreaker | None = None,
        *,
        keepalive_seconds: float | None = None,
    ) -> None:
        http_client: httpx.AsyncClient | None = None
        if keepalive_seconds is not None:
            # The SDK's default client, with only the idle-connection lifetime
            # changed: turns in a spoken conversation are seconds apart, and a
            # connection that has already expired costs a fresh TLS handshake
            # before the model can even start.
            http_client = anthropic.DefaultAsyncHttpxClient(
                limits=httpx.Limits(
                    max_connections=_MAX_CONNECTIONS,
                    max_keepalive_connections=_MAX_KEEPALIVE_CONNECTIONS,
                    keepalive_expiry=keepalive_seconds,
                )
            )
        self._client = anthropic.AsyncAnthropic(
            api_key=api_key, max_retries=2, http_client=http_client
        )
        self._breaker = breaker or CircuitBreaker()

    async def close(self) -> None:
        await self._client.close()

    async def stream_chat(self, request: ChatRequest) -> AsyncIterator[str | StreamEnd]:
        """Yields text deltas, then exactly one StreamEnd.

        A model-side refusal is NOT an error here: it arrives as
        StreamEnd(stop_reason="refusal"), possibly after some text, and the
        caller decides (fall back if nothing was spoken, stop if something was).
        """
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
        settled = False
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
                settled = True
                yield StreamEnd(stop_reason=final.stop_reason or "end_turn", usage=usage)
        except anthropic.APIError as exc:
            self._breaker.record_failure()
            settled = True
            log.warning("anthropic_stream_failed", model=request.model, error=str(exc))
            raise UpstreamUnavailable(f"anthropic stream failed: {exc}") from exc
        finally:
            if not settled:
                # Cancelled or closed mid-stream (client gone, speculative start
                # discarded): no verdict on the API's health either way.
                self._breaker.record_abandoned()

    async def complete_json(self, request: JsonRequest) -> JsonResult:
        """Structured-output utility call — router and guardrail verdicts.

        Raises ModelRefused when the model's own safety classifiers decline
        the request, so a caller never mistakes "declined to look" for a clean
        verdict.
        """
        # These are one-line classifications on the critical path: no thinking.
        # (Thinking would also count against the small max_tokens.)
        extra = _thinking_and_output_config(request.model, None)
        self._breaker.before_call()
        settled = False
        try:
            response = await self._client.messages.create(
                model=request.model,
                max_tokens=request.max_tokens,
                system=request.system,
                messages=[{"role": "user", "content": request.user_content}],
                output_config={"format": {"type": "json_schema", "schema": request.schema}},
                timeout=_UTILITY_TIMEOUT_SECONDS,
                **extra,
            )
            settled = True
        except anthropic.APIError as exc:
            self._breaker.record_failure()
            settled = True
            log.warning("anthropic_json_failed", model=request.model, error=str(exc))
            raise UpstreamUnavailable(f"anthropic utility call failed: {exc}") from exc
        finally:
            if not settled:
                self._breaker.record_abandoned()

        self._breaker.record_success()
        if response.stop_reason == REFUSAL_STOP_REASON:
            log.warning("anthropic_json_refused", model=request.model)
            raise ModelRefused(f"{request.model} declined a utility call")
        text = next((b.text for b in response.content if b.type == "text"), "{}")
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise UpstreamUnavailable("utility call returned non-JSON") from exc
        if not isinstance(data, dict):
            raise UpstreamUnavailable("utility call returned non-object JSON")
        return JsonResult(data=data, usage=_usage_from(response.usage))
