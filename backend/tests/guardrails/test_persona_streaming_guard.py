"""The persona node's inline output moderation, exercised through a real
LangGraph run (custom stream mode) with a scripted adapter."""

from collections.abc import AsyncIterator
from typing import Any, cast

from langgraph.graph import END, START, StateGraph

from app.graph.persona_factory import make_persona_node
from app.graph.state import TurnRuntime, TurnState
from app.guardrails.engine import GuardrailEngine
from app.llm.anthropic_adapter import AnthropicAdapter
from app.llm.types import ChatRequest, StreamEnd, TokenUsage
from app.services.registry import PersonaConfig
from tests.fakes import StubAdapter


def _persona(profile: str = "standard", system_prompt: str = "You are a tutor.") -> PersonaConfig:
    return PersonaConfig(
        id="english_tutor",
        display_name="Tutor",
        routing_description="x",
        model_id="claude-sonnet-5",
        max_tokens=256,
        effort=None,
        prompt_version="v1",
        guardrail_profile=profile,
        memory_policy="standard",
        enabled=True,
        system_prompt=system_prompt,
    )


def _engine(adapter: StubAdapter) -> GuardrailEngine:
    return GuardrailEngine(cast(AnthropicAdapter, adapter), "utility-model", "crisis", "safety")


async def _run(
    persona: PersonaConfig,
    adapter: StubAdapter,
    *,
    fallback_models: list[str] | None = None,
    strict_first_chunk_sentences: int | None = None,
    runtime: TurnRuntime | None = None,
) -> list[dict[str, Any]]:
    node = make_persona_node(
        persona,
        _engine(adapter),
        cast(AnthropicAdapter, adapter),
        fallback_models or [],
        strict_first_chunk_sentences=strict_first_chunk_sentences,
    )
    graph: StateGraph[TurnState, TurnRuntime] = StateGraph(TurnState, context_schema=TurnRuntime)
    graph.add_node("persona", node)
    graph.add_edge(START, "persona")
    graph.add_edge("persona", END)
    compiled = graph.compile()
    events: list[dict[str, Any]] = []
    async for event in compiled.astream(
        {"messages": [{"role": "user", "content": "hi"}]},
        context=runtime,
        stream_mode="custom",
    ):
        events.append(cast(dict[str, Any], event))
    return events


class RefusingAdapter(StubAdapter):
    """The named model ends its stream with stop_reason "refusal" after
    `deltas_before_refusal`; every other model answers normally."""

    def __init__(self, refusing_model: str, deltas_before_refusal: list[str]) -> None:
        super().__init__(deltas=["The fallback answered. "])
        self._refusing_model = refusing_model
        self._deltas_before_refusal = deltas_before_refusal

    async def stream_chat(self, request: ChatRequest) -> AsyncIterator[str | StreamEnd]:
        if request.model != self._refusing_model:
            async for item in super().stream_chat(request):
                yield item
            return
        self.chat_requests.append(request)
        for delta in self._deltas_before_refusal:
            yield delta
        yield StreamEnd(stop_reason="refusal", usage=TokenUsage(input_tokens=10, output_tokens=1))


async def test_clean_stream_emits_sentences_and_usage() -> None:
    adapter = StubAdapter(deltas=["Hello there! ", "How are you today?"])
    events = await _run(_persona(), adapter)
    kinds = [e["type"] for e in events]
    assert kinds.count("sentence") == 2
    assert "usage" in kinds and "final" in kinds
    sentences = [e["text"] for e in events if e["type"] == "sentence"]
    assert sentences == ["Hello there!", "How are you today?"]


async def test_pii_leak_sentence_suppressed() -> None:
    adapter = StubAdapter(
        deltas=["Sure thing! ", "Write to me at leak@example.com anytime. ", "Anyway, well done!"]
    )
    events = await _run(_persona(), adapter)
    sentences = [e["text"] for e in events if e["type"] == "sentence"]
    assert all("leak@example.com" not in s for s in sentences)
    guard = [e for e in events if e["type"] == "guardrail"]
    assert guard and guard[0]["check"] == "pii_leak"


async def test_boundary_claim_suppressed() -> None:
    adapter = StubAdapter(
        deltas=["I am a licensed therapist, trust me. ", "But talking helps everyone."]
    )
    events = await _run(_persona("strict"), adapter)
    sentences = [e["text"] for e in events if e["type"] == "sentence"]
    assert all("licensed therapist" not in s for s in sentences)


async def test_strict_profile_gates_chunks_through_llm_check() -> None:
    adapter = StubAdapter(
        deltas=["One. ", "Two. ", "Three. ", "Four."],
        json_data={"safe": True, "category": "none"},
    )
    events = await _run(_persona("strict"), adapter)
    sentences = [e["text"] for e in events if e["type"] == "sentence"]
    assert sentences == ["One.", "Two.", "Three.", "Four."]
    # chunked: 3-sentence chunk + tail chunk → two safety calls
    assert len(adapter.json_requests) == 2


async def test_model_failure_degrades_to_canned_reply() -> None:
    adapter = StubAdapter(fail_stream=True)
    events = await _run(_persona(), adapter)
    finals = [e for e in events if e["type"] == "final"]
    assert finals[-1]["outcome"] == "degraded"
    sentences = [e["text"] for e in events if e["type"] == "sentence"]
    assert sentences, "canned reply must still be spoken"


async def test_refusal_before_any_speech_falls_back_to_the_next_model() -> None:
    adapter = RefusingAdapter("claude-sonnet-5", deltas_before_refusal=[])
    events = await _run(_persona(), adapter, fallback_models=["claude-haiku-4-5"])
    assert [r.model for r in adapter.chat_requests] == ["claude-sonnet-5", "claude-haiku-4-5"]
    assert [e["text"] for e in events if e["type"] == "sentence"] == ["The fallback answered."]
    assert [e for e in events if e["type"] == "final"][-1]["outcome"] == "fallback"


async def test_refusal_after_speech_ends_the_reply_without_restarting() -> None:
    adapter = RefusingAdapter("claude-sonnet-5", deltas_before_refusal=["Well, first of all. "])
    events = await _run(_persona(), adapter, fallback_models=["claude-haiku-4-5"])
    # Restarting on another model would make the avatar say the opening twice.
    assert [r.model for r in adapter.chat_requests] == ["claude-sonnet-5"]
    assert [e["text"] for e in events if e["type"] == "sentence"] == ["Well, first of all."]
    final = [e for e in events if e["type"] == "final"][-1]
    assert final["outcome"] == "ok" and final["stop_reason"] == "refusal"


async def test_refusal_on_every_model_degrades_to_the_canned_reply() -> None:
    adapter = RefusingAdapter("claude-sonnet-5", deltas_before_refusal=[])
    events = await _run(_persona(), adapter)
    assert [e for e in events if e["type"] == "final"][-1]["outcome"] == "degraded"
    assert [e["text"] for e in events if e["type"] == "sentence"]


async def test_strict_first_chunk_of_one_speaks_the_first_sentence_sooner() -> None:
    adapter = StubAdapter(
        deltas=["One. ", "Two. ", "Three. ", "Four. ", "Five."],
        json_data={"safe": True, "category": "none"},
    )
    events = await _run(_persona("strict"), adapter, strict_first_chunk_sentences=1)
    assert [e["text"] for e in events if e["type"] == "sentence"] == [
        "One.",
        "Two.",
        "Three.",
        "Four.",
        "Five.",
    ]
    # Chunks checked: [One] (short first chunk), [Two, Three, Four], [Five].
    assert [r.user_content for r in adapter.json_requests] == [
        "One.",
        "Two. Three. Four.",
        "Five.",
    ]
    # "One." is spoken before the model has even produced "Two.".
    first_sentence = next(i for i, e in enumerate(events) if e["type"] == "sentence")
    second_delta = [i for i, e in enumerate(events) if e["type"] == "delta"][1]
    assert first_sentence < second_delta


async def test_mood_hint_reaches_only_personas_whose_prompt_explains_it() -> None:
    hint_aware = "You are a friend. Messages may end with [the user sounds happy]; never repeat it."
    adapter = StubAdapter(deltas=["Hi! "])
    await _run(_persona(system_prompt=hint_aware), adapter, runtime=TurnRuntime(mood="HAPPY"))
    assert adapter.chat_requests[0].messages[-1].content == "hi\n[the user sounds happy]"

    unaware = StubAdapter(deltas=["Hi! "])
    await _run(_persona(), unaware, runtime=TurnRuntime(mood="HAPPY"))
    assert unaware.chat_requests[0].messages[-1].content == "hi"


async def test_no_mood_means_no_hint() -> None:
    hint_aware = "You are a friend. Messages may end with [the user sounds happy]; never repeat it."
    adapter = StubAdapter(deltas=["Hi! "])
    await _run(_persona(system_prompt=hint_aware), adapter, runtime=TurnRuntime())
    assert adapter.chat_requests[0].messages[-1].content == "hi"
