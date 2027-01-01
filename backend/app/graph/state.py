"""Supervisor graph state.

`messages` accumulates across turns via the checkpointer (thread_id =
conversation_id) — that is the per-conversation memory. Everything else is
per-turn control flow, overwritten each invocation. Usage/verdict reporting
for audit flows over the custom stream (see events.py), not through state, so
per-turn accounting never leaks across checkpointed turns.
"""

import operator
from dataclasses import dataclass
from typing import Annotated, Any, TypedDict

from app.graph.speculative import SpeculativeReply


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


@dataclass
class TurnRuntime:
    """Per-turn run context, handed to the graph as `context=`. Holds what must
    NOT be checkpointed with TurnState: live objects, and hints that shape one
    reply without becoming part of the stored conversation."""

    # Detected-emotion hint from the client (e.g. "happy"); sent to the model
    # on this turn's user message only.
    mood: str | None = None
    # Persona model stream started before the input gate decided (see
    # speculative.py). None when speculation is off or did not apply.
    speculative: SpeculativeReply | None = None
