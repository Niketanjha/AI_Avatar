"""Persona node factory — one factory, config-driven (architecture.md §3).

The node streams the persona model through the guardrail engine:
raw deltas are emitted immediately (caption preview, retractable), sentences
only after rule checks pass, and under the `strict` profile sentences are
additionally gated per chunk through the LLM safety check before emission.
The assistant message stored in history contains only what was actually
emitted (spoken).

Graceful degradation (architecture.md §10): persona model → fallback chain →
canned reply, each step audited via usage/final events.
"""

from typing import Any

from langgraph.config import get_stream_writer

from app.core.errors import UpstreamUnavailable
from app.core.logging import get_logger
from app.graph.events import (
    delta_event,
    final_event,
    guardrail_event,
    sentence_event,
    usage_event,
)
from app.graph.state import TurnState
from app.guardrails.engine import GuardrailEngine
from app.guardrails.profiles import get_profile
from app.guardrails.verdict import Action
from app.llm.anthropic_adapter import AnthropicAdapter
from app.llm.types import ChatMessage, ChatRequest, StreamEnd
from app.services.registry import PersonaConfig

log = get_logger(__name__)

MAX_HISTORY_MESSAGES = 24

CANNED_DEGRADED_REPLY = "I'm having a little trouble thinking right now. Give me a moment and ask me again."


class _Emitter:
    """Applies output guardrails to the sentence stream before emission."""

    def __init__(self, engine: GuardrailEngine, profile_name: str, writer: Any) -> None:
        self._engine = engine
        self._profile = get_profile(profile_name)
        self._writer = writer
        self._pending: list[str] = []  # strict-mode chunk buffer
        self.emitted: list[str] = []
        self.suppressions = 0

    async def feed(self, sentence: str) -> None:
        verdict = self._engine.check_sentence(sentence, self._profile)
        if verdict.action != Action.PASS:
            self.suppressions += 1
            self._writer(
                guardrail_event("output", verdict.action.value, verdict.category, verdict.check)
            )
            return
        if self._profile.llm_output_mode == "sync":
            self._pending.append(sentence)
            if len(self._pending) >= self._profile.sync_chunk_sentences:
                await self._flush_chunk()
        else:
            self._emit(sentence)

    async def finish(self) -> None:
        if self._pending:
            await self._flush_chunk()

    async def _flush_chunk(self) -> None:
        chunk, self._pending = self._pending, []
        verdict, usage = await self._engine.output_llm(" ".join(chunk))
        if usage.input_tokens or usage.output_tokens:
            self._writer(usage_event("utility", usage, "output_safety"))
        if verdict.action != Action.PASS:
            self.suppressions += 1
            self._writer(
                guardrail_event("output", verdict.action.value, verdict.category, verdict.check)
            )
            return
        for sentence in chunk:
            self._emit(sentence)

    def _emit(self, sentence: str) -> None:
        self.emitted.append(sentence)
        self._writer(sentence_event(sentence))


def make_persona_node(
    config: PersonaConfig,
    engine: GuardrailEngine,
    adapter: AnthropicAdapter,
    fallback_models: list[str],
) -> Any:
    async def persona_node(state: TurnState) -> dict[str, Any]:
        writer = get_stream_writer()
        from app.text.sentence_buffer import SentenceBuffer

        system = config.system_prompt
        memory_context = state.get("memory_context") or ""
        if memory_context:
            system = f"{system}\n\n# Notes about this learner/user from earlier sessions\n\n{memory_context}"

        history = state.get("messages", [])[-MAX_HISTORY_MESSAGES:]
        messages = [ChatMessage(role=m["role"], content=m["content"]) for m in history]

        models = [config.model_id] + [m for m in fallback_models if m != config.model_id]
        outcome = "ok"
        for index, model in enumerate(models):
            emitter = _Emitter(engine, config.guardrail_profile, writer)
            buffer = SentenceBuffer()
            stop_reason = "end_turn"
            try:
                request = ChatRequest(
                    model=model,
                    system=system,
                    messages=messages,
                    max_tokens=config.max_tokens,
                    effort=config.effort if index == 0 else None,
                )
                async for item in adapter.stream_chat(request):
                    if isinstance(item, StreamEnd):
                        stop_reason = item.stop_reason
                        writer(usage_event(model, item.usage, "persona"))
                    else:
                        writer(delta_event(item))
                        for sentence in buffer.push(item):
                            await emitter.feed(sentence)
                tail = buffer.flush()
                if tail is not None:
                    await emitter.feed(tail)
                await emitter.finish()
            except UpstreamUnavailable:
                log.warning("persona_model_failed", model=model, persona=config.id)
                continue

            if index > 0:
                outcome = "fallback"
            reply = " ".join(emitter.emitted)
            if not reply:
                # Everything suppressed — give the user something speakable.
                reply = "Let's talk about something else."
                writer(sentence_event(reply))
            writer(final_event(outcome, stop_reason, model))
            return {
                "messages": [{"role": "assistant", "content": reply}],
                "outcome": outcome,
            }

        # Entire chain failed → canned degradation.
        writer(sentence_event(CANNED_DEGRADED_REPLY))
        writer(final_event("degraded", "error", None))
        return {
            "messages": [{"role": "assistant", "content": CANNED_DEGRADED_REPLY}],
            "outcome": "degraded",
        }

    return persona_node
