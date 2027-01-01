"""The persona node's inline output moderation, exercised through a real
LangGraph run (custom stream mode) with a scripted adapter."""

from typing import Any, cast

from langgraph.graph import END, START, StateGraph

from app.graph.persona_factory import make_persona_node
from app.graph.state import TurnState
from app.guardrails.engine import GuardrailEngine
from app.llm.anthropic_adapter import AnthropicAdapter
from app.services.registry import PersonaConfig
from tests.fakes import StubAdapter


def _persona(profile: str = "standard") -> PersonaConfig:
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
        system_prompt="You are a tutor.",
    )


def _engine(adapter: StubAdapter) -> GuardrailEngine:
    return GuardrailEngine(cast(AnthropicAdapter, adapter), "utility-model", "crisis", "safety")


async def _run(persona: PersonaConfig, adapter: StubAdapter) -> list[dict[str, Any]]:
    node = make_persona_node(persona, _engine(adapter), cast(AnthropicAdapter, adapter), [])
    graph: StateGraph[TurnState] = StateGraph(TurnState)
    graph.add_node("persona", node)
    graph.add_edge(START, "persona")
    graph.add_edge("persona", END)
    compiled = graph.compile()
    events: list[dict[str, Any]] = []
    async for event in compiled.astream(
        {"messages": [{"role": "user", "content": "hi"}]}, stream_mode="custom"
    ):
        events.append(cast(dict[str, Any], event))
    return events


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
