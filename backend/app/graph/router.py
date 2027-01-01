"""Router node: explicit persona selection is a lookup; otherwise a Haiku
classification over the registry's routing descriptions (architecture.md §3).
Low-confidence or failed classification falls back to the default persona
([DECISION NEEDED] #1 — english_tutor)."""

from typing import Any

from langgraph.config import get_stream_writer

from app.core.errors import UpstreamUnavailable
from app.core.logging import get_logger
from app.graph.events import usage_event
from app.graph.state import TurnState
from app.llm.anthropic_adapter import AnthropicAdapter
from app.llm.types import JsonRequest
from app.services.registry import PersonaRegistry

log = get_logger(__name__)

DEFAULT_PERSONA = "english_tutor"


def make_router_node(
    registry: PersonaRegistry, adapter: AnthropicAdapter, utility_model: str
) -> Any:
    async def router(state: TurnState) -> dict[str, Any]:
        requested = state.get("requested_persona_id")
        if requested and registry.get(requested) is not None:
            return {"routing": {"persona_id": requested, "method": "explicit"}}

        enabled = registry.enabled()
        if len(enabled) == 1:
            return {"routing": {"persona_id": enabled[0].id, "method": "only_option"}}

        writer = get_stream_writer()
        ids = [p.id for p in enabled]
        descriptions = "\n".join(f"- {p.id}: {p.routing_description}" for p in enabled)
        message = state["messages"][-1]["content"] if state.get("messages") else ""
        schema: dict[str, object] = {
            "type": "object",
            "properties": {
                "persona": {"type": "string", "enum": ids},
                "confidence": {"type": "string", "enum": ["high", "low"]},
            },
            "required": ["persona", "confidence"],
            "additionalProperties": False,
        }
        try:
            result = await adapter.complete_json(
                JsonRequest(
                    model=utility_model,
                    system=registry.system_prompt("router"),
                    user_content=f"Personas:\n{descriptions}\n\nUser message:\n{message}",
                    schema=schema,
                    max_tokens=128,
                )
            )
        except UpstreamUnavailable:
            log.warning("router_classification_unavailable_using_default")
            return {"routing": {"persona_id": _default(ids), "method": "default_unavailable"}}

        writer(usage_event(utility_model, result.usage, "router"))
        persona = str(result.data.get("persona", ""))
        confidence = str(result.data.get("confidence", "low"))
        if persona not in ids or confidence == "low":
            return {"routing": {"persona_id": _default(ids), "method": "default_low_confidence"}}
        return {"routing": {"persona_id": persona, "method": "classified"}}

    return router


def _default(enabled_ids: list[str]) -> str:
    return DEFAULT_PERSONA if DEFAULT_PERSONA in enabled_ids else enabled_ids[0]
