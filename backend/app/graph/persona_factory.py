"""Persona node factory — one factory, config-driven (architecture.md §3).

The node streams the persona model through the guardrail engine:
raw deltas are emitted immediately (caption preview, retractable), sentences
only after rule checks pass, and under the `strict` profile sentences are
additionally gated per chunk through the LLM safety check before emission.
The assistant message stored in history contains only what was actually
emitted (spoken).

The model stream may have been started early by the supervisor's
`persona_prefetch` branch (speculative.py). This node runs only after the gate
has passed, so reading that stream here keeps the rule: nothing the model says
is emitted before the input checks clear.

Graceful degradation (architecture.md §10): persona model → fallback chain →
canned reply, each step audited via usage/final events.
"""

from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any

from langgraph.config import get_stream_writer
from langgraph.runtime import Runtime

from app.core.errors import UpstreamUnavailable
from app.core.logging import get_logger
from app.graph.events import (
    delta_event,
    final_event,
    guardrail_event,
    sentence_event,
    stage_event,
    usage_event,
)
from app.graph.state import TurnRuntime, TurnState
from app.guardrails.engine import GuardrailEngine
from app.guardrails.profiles import get_profile
from app.guardrails.verdict import Action
from app.llm.anthropic_adapter import AnthropicAdapter
from app.llm.types import REFUSAL_STOP_REASON, ChatMessage, ChatRequest, StreamEnd
from app.services.registry import PersonaConfig
from app.text.sentence_buffer import SentenceBuffer

log = get_logger(__name__)

MAX_HISTORY_MESSAGES = 24

CANNED_DEGRADED_REPLY = "I'm having a little trouble thinking right now. Give me a moment and ask me again."

# A persona prompt that explains this hint opts the persona in to receiving it.
# Prompts that never mention it (written before the hint existed) would have
# the model read it as something the user said.
MOOD_HINT_MARKER = "[the user sounds"


def build_chat_request(
    config: PersonaConfig,
    state: TurnState,
    model: str,
    *,
    primary: bool,
    mood: str | None,
) -> ChatRequest:
    """The persona model request for this turn. One builder for both callers
    (the speculative start and the persona node) so the two can never drift."""
    system = config.system_prompt
    memory_context = state.get("memory_context") or ""
    if memory_context:
        system = f"{system}\n\n# Notes about this learner/user from earlier sessions\n\n{memory_context}"

    history = state.get("messages", [])[-MAX_HISTORY_MESSAGES:]
    messages = [ChatMessage(role=m["role"], content=m["content"]) for m in history]
    if mood and MOOD_HINT_MARKER in config.system_prompt and messages and messages[-1].role == "user":
        # Rides on the outgoing message only; the stored conversation stays clean.
        hinted = f"{messages[-1].content}\n{MOOD_HINT_MARKER} {mood.lower()}]"
        messages[-1] = ChatMessage(role="user", content=hinted)

    return ChatRequest(
        model=model,
        system=system,
        messages=messages,
        max_tokens=config.max_tokens,
        effort=config.effort if primary else None,
    )


class _Emitter:
    """Applies output guardrails to the sentence stream before emission."""

    def __init__(
        self,
        engine: GuardrailEngine,
        profile_name: str,
        writer: Any,
        first_chunk_sentences: int | None = None,
    ) -> None:
        self._engine = engine
        self._profile = get_profile(profile_name)
        if first_chunk_sentences is not None:
            self._profile = replace(self._profile, sync_first_chunk_sentences=first_chunk_sentences)
        self._writer = writer
        self._pending: list[str] = []  # strict-mode chunk buffer
        self._chunk_size = self._profile.sync_first_chunk_sentences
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
            if len(self._pending) >= self._chunk_size:
                await self._flush_chunk()
        else:
            self._emit(sentence)

    async def finish(self) -> None:
        if self._pending:
            await self._flush_chunk()

    async def _flush_chunk(self) -> None:
        chunk, self._pending = self._pending, []
        # Only the first chunk may be short (earlier first audio); the rest
        # use the profile's regular size.
        self._chunk_size = self._profile.sync_chunk_sentences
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
    *,
    strict_first_chunk_sentences: int | None = None,
) -> Any:
    async def persona_node(state: TurnState, runtime: Runtime[TurnRuntime]) -> dict[str, Any]:
        writer = get_stream_writer()
        turn = runtime.context
        mood = turn.mood if turn is not None else None
        speculative = turn.speculative if turn is not None else None

        models = [config.model_id] + [m for m in fallback_models if m != config.model_id]
        outcome = "ok"
        for index, model in enumerate(models):
            emitter = _Emitter(
                engine, config.guardrail_profile, writer, strict_first_chunk_sentences
            )
            buffer = SentenceBuffer()
            stop_reason = "end_turn"
            source: AsyncIterator[str | StreamEnd]
            early = speculative if index == 0 else None
            if early is not None and not early.matches(config.id, model):
                # Started for a persona/model this turn did not end up using.
                await early.cancel()
                early = None
            try:
                if early is not None:
                    source = early.items()
                    writer(stage_event("model_start", early.started_at))
                else:
                    request = build_chat_request(
                        config, state, model, primary=index == 0, mood=mood
                    )
                    source = adapter.stream_chat(request)
                    writer(stage_event("model_start"))
                first_item = True
                async for item in source:
                    if first_item:
                        first_item = False
                        # For an early-started stream this is when the model
                        # produced it, not when the gate let us read it.
                        writer(
                            stage_event(
                                "model_first_token", early.first_item_at if early else None
                            )
                        )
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

            if stop_reason == REFUSAL_STOP_REASON and not emitter.emitted:
                # The model's own safety classifiers declined before anything
                # was spoken: same as a failed model — try the next one. (A
                # refusal after some speech ends the reply where it stopped;
                # restarting would make the avatar say the opening twice.)
                log.warning("persona_model_refused", model=model, persona=config.id)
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
