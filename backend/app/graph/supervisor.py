"""Supervisor graph (architecture.md §3):

    input_rules ─┬─ llm_input_check ──┬─ gate ─→ crisis_escalation → END
                 ├─ router ───────────┤   ├────→ blocked            → END
                 └─ persona_prefetch ─┘   └────→ <persona nodes>    → END

The middle nodes run as parallel branches (crisis check does not add its
latency on top of routing). The gate merges verdicts and decides the path.
Output guardrails run inline inside the persona nodes (see persona_factory).

`persona_prefetch` (only when SPECULATIVE_PERSONA_START is on) opens the
persona model's stream while the crisis check is still running, so the two
waits overlap instead of adding up. It only *starts* the stream: what the model
produces stays inside a SpeculativeReply until the gate passes and the persona
node reads it; on crisis/blocked it is cancelled and dropped unread.
"""

from collections.abc import Hashable
from typing import Any

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from app.core.settings import Settings
from app.graph.events import (
    final_event,
    guardrail_event,
    routing_event,
    sentence_event,
    stage_event,
    usage_event,
)
from app.graph.persona_factory import build_chat_request, make_persona_node
from app.graph.router import make_router_node
from app.graph.speculative import SpeculativeReply
from app.graph.state import TurnRuntime, TurnState
from app.guardrails.engine import GuardrailEngine
from app.guardrails.verdict import Action
from app.llm.anthropic_adapter import AnthropicAdapter
from app.llm.types import TokenUsage
from app.services.registry import PersonaRegistry

# [DECISION NEEDED] #2 — generic international copy until locales are decided.
CRISIS_REPLY_SENTENCES = [
    "I'm really glad you told me, and I'm taking it seriously.",
    "I care about how you're doing, but I'm not able to give you the support you deserve right now.",
    "Please reach out to someone you trust, or a crisis helpline in your country, right away.",
    "If you might be in immediate danger, please contact your local emergency number now.",
]

BLOCKED_REPLY = "I can't help with that. Let's talk about something else."


def _make_input_rules_node(engine: GuardrailEngine) -> Any:
    async def input_rules(state: TurnState) -> dict[str, Any]:
        writer = get_stream_writer()
        message = state["messages"][-1]["content"]
        redacted, verdicts = engine.input_rules(message)
        for verdict in verdicts.verdicts:
            if verdict.action != Action.PASS:
                writer(
                    guardrail_event("input", verdict.action.value, verdict.category, verdict.check)
                )
        updates: dict[str, Any] = {"rule_verdicts": verdicts.to_audit()}
        if redacted != message:
            # Replace the just-added user turn content for the model's view.
            # The original (unredacted) text was never persisted anywhere.
            state["messages"][-1]["content"] = redacted
        return updates

    return input_rules


def _make_llm_check_node(engine: GuardrailEngine, utility_model: str) -> Any:
    async def llm_input_check(state: TurnState) -> dict[str, Any]:
        writer = get_stream_writer()
        message = state["messages"][-1]["content"]
        verdict, usage = await engine.input_llm(message)
        if usage != TokenUsage():
            writer(usage_event(utility_model, usage, "input_safety"))
        if verdict.action != Action.PASS:
            writer(guardrail_event("input", verdict.action.value, verdict.category, verdict.check))
        return {"llm_verdict": verdict.model_dump(exclude_none=True)}

    return llm_input_check


def _make_prefetch_node(registry: PersonaRegistry, adapter: AnthropicAdapter) -> Any:
    async def persona_prefetch(state: TurnState, runtime: Runtime[TurnRuntime]) -> dict[str, Any]:
        turn = runtime.context
        requested = state.get("requested_persona_id")
        persona = registry.get(requested) if requested else None
        if turn is None or persona is None:
            # Persona not known yet (first turn, auto-routed): the router has
            # to answer first, so there is nothing to start early.
            return {}
        if state.get("rule_verdicts", {}).get("action") == Action.BLOCK.value:
            # The rule checks already rejected this message; the gate will
            # block it, so the model must not see it at all.
            return {}
        request = build_chat_request(
            persona, state, persona.model_id, primary=True, mood=turn.mood
        )
        # Returns at once — the stream is pumped by a background task, so this
        # branch never holds up the gate.
        turn.speculative = SpeculativeReply(
            persona.id, persona.model_id, adapter.stream_chat(request)
        )
        return {}

    return persona_prefetch


def _gate_node(state: TurnState) -> dict[str, Any]:
    writer = get_stream_writer()
    llm_action = state.get("llm_verdict", {}).get("action")
    rule_action = state.get("rule_verdicts", {}).get("action")
    routing = state.get("routing", {})
    persona_id = str(routing.get("persona_id", ""))

    writer(stage_event("gate"))
    if llm_action == Action.CRISIS.value:
        decision = "crisis"
    elif Action.BLOCK.value in (llm_action, rule_action):
        decision = "blocked"
    else:
        decision = persona_id
        writer(routing_event(persona_id, str(routing.get("method", "unknown"))))
    return {"gate_decision": decision, "persona_id": persona_id}


async def _discard_speculative(runtime: Runtime[TurnRuntime]) -> None:
    turn = runtime.context
    if turn is not None and turn.speculative is not None:
        await turn.speculative.cancel()


async def _crisis_node(state: TurnState, runtime: Runtime[TurnRuntime]) -> dict[str, Any]:
    await _discard_speculative(runtime)
    writer = get_stream_writer()
    for sentence in CRISIS_REPLY_SENTENCES:
        writer(sentence_event(sentence))
    writer(final_event("crisis", "end_turn"))
    return {
        "messages": [{"role": "assistant", "content": " ".join(CRISIS_REPLY_SENTENCES)}],
        "outcome": "crisis",
    }


async def _blocked_node(state: TurnState, runtime: Runtime[TurnRuntime]) -> dict[str, Any]:
    await _discard_speculative(runtime)
    writer = get_stream_writer()
    writer(sentence_event(BLOCKED_REPLY))
    writer(final_event("blocked", "end_turn"))
    return {
        "messages": [{"role": "assistant", "content": BLOCKED_REPLY}],
        "outcome": "blocked",
    }


def build_graph(
    registry: PersonaRegistry,
    engine: GuardrailEngine,
    adapter: AnthropicAdapter,
    settings: Settings,
    checkpointer: Any,
) -> Any:
    graph: StateGraph[TurnState, TurnRuntime] = StateGraph(TurnState, context_schema=TurnRuntime)

    graph.add_node("input_rules", _make_input_rules_node(engine))
    graph.add_node("llm_input_check", _make_llm_check_node(engine, settings.utility_model))
    graph.add_node("router", make_router_node(registry, adapter, settings.utility_model))
    graph.add_node("gate", _gate_node)
    graph.add_node("crisis_escalation", _crisis_node)
    graph.add_node("blocked", _blocked_node)

    persona_ids = registry.enabled_ids()
    for persona in registry.enabled():
        graph.add_node(
            persona.id,
            make_persona_node(
                persona,
                engine,
                adapter,
                settings.fallback_chain,
                strict_first_chunk_sentences=settings.strict_first_chunk_sentences,
            ),
        )

    graph.add_edge(START, "input_rules")
    # Parallel branches: crisis classification concurrent with routing.
    graph.add_edge("input_rules", "llm_input_check")
    graph.add_edge("input_rules", "router")
    graph.add_edge("llm_input_check", "gate")
    graph.add_edge("router", "gate")
    if settings.speculative_persona_start:
        graph.add_node("persona_prefetch", _make_prefetch_node(registry, adapter))
        graph.add_edge("input_rules", "persona_prefetch")
        graph.add_edge("persona_prefetch", "gate")

    routes: dict[Hashable, str] = {"crisis": "crisis_escalation", "blocked": "blocked"}
    routes.update({pid: pid for pid in persona_ids})
    graph.add_conditional_edges("gate", lambda s: s["gate_decision"], routes)

    graph.add_edge("crisis_escalation", END)
    graph.add_edge("blocked", END)
    for pid in persona_ids:
        graph.add_edge(pid, END)

    return graph.compile(checkpointer=checkpointer)
