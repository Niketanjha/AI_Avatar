"""Supervisor graph state.

`messages` accumulates across turns via the checkpointer (thread_id =
conversation_id) — that is the per-conversation memory. Everything else is
per-turn control flow, overwritten each invocation. Usage/verdict reporting
for audit flows over the custom stream (see events.py), not through state, so
per-turn accounting never leaks across checkpointed turns.
"""

import operator
from typing import Annotated, Any, TypedDict


class TurnState(TypedDict, total=False):
    # Conversation history (checkpointed): [{"role": "user"|"assistant", "content": str}]
    messages: Annotated[list[dict[str, str]], operator.add]

    # Per-turn inputs
    device_id: str
    requested_persona_id: str | None
    memory_context: str

    # Per-turn control flow
    rule_verdicts: dict[str, Any]  # written by input_rules
    llm_verdict: dict[str, Any]  # written by llm_input_check (parallel branch)
    routing: dict[str, Any]  # written by router (parallel branch)
    gate_decision: str  # "crisis" | "blocked" | persona id
    persona_id: str
    outcome: str
