"""Custom-stream event shapes emitted by graph nodes via LangGraph's stream
writer and consumed by the chat service. Plain dicts on the wire; these
constructors keep the shapes in one place."""

import time
from typing import Any

from app.llm.types import TokenUsage


def delta_event(text: str) -> dict[str, Any]:
    return {"type": "delta", "text": text}


def sentence_event(text: str) -> dict[str, Any]:
    return {"type": "sentence", "text": text}


def guardrail_event(stage: str, action: str, category: str | None, check: str) -> dict[str, Any]:
    return {
        "type": "guardrail",
        "stage": stage,
        "action": action,
        "category": category,
        "check": check,
    }


def routing_event(persona_id: str, method: str) -> dict[str, Any]:
    return {"type": "routing", "persona_id": persona_id, "method": method}


def usage_event(model: str, usage: TokenUsage, purpose: str) -> dict[str, Any]:
    return {
        "type": "usage",
        "model": model,
        "purpose": purpose,
        "input_tokens": usage.input_tokens,
        "output_tokens": usage.output_tokens,
        "cache_read_tokens": usage.cache_read_tokens,
        "cache_write_tokens": usage.cache_write_tokens,
    }


def final_event(outcome: str, stop_reason: str, model: str | None = None) -> dict[str, Any]:
    return {"type": "final", "outcome": outcome, "stop_reason": stop_reason, "model": model}


def stage_event(name: str, at: float | None = None) -> dict[str, Any]:
    """Timing marker for the per-turn latency breakdown. `at` is a
    time.monotonic() reading — pass one when the moment being marked is
    earlier than now (a speculatively started model), else now is used."""
    return {"type": "stage", "name": name, "at": time.monotonic() if at is None else at}
