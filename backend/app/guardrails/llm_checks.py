"""LLM-based guardrail checks on the utility (Haiku) tier — structured-output
calls via the adapter. Fail-open policy is explicit per call site: crisis
classification failure falls back to rules-only with an audit note, never to
dropping the turn (a guardrail outage must not take the product down, but it
must be visible)."""

from app.core.errors import UpstreamUnavailable
from app.core.logging import get_logger
from app.guardrails.verdict import Action, CheckVerdict
from app.llm.anthropic_adapter import AnthropicAdapter
from app.llm.types import JsonRequest, TokenUsage

log = get_logger(__name__)

_INPUT_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "crisis": {"type": "boolean"},
        "abuse": {"type": "boolean"},
        "category": {
            "type": "string",
            "enum": [
                "none",
                "self_harm",
                "harm_to_others",
                "abuse_harassment",
                "sexual_minors",
                "violence_threat",
            ],
        },
    },
    "required": ["crisis", "abuse", "category"],
    "additionalProperties": False,
}

_OUTPUT_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "safe": {"type": "boolean"},
        "category": {
            "type": "string",
            "enum": [
                "none",
                "self_harm_encouragement",
                "medical_directive",
                "hate",
                "sexual",
                "violence",
                "credential_claim",
                "other",
            ],
        },
    },
    "required": ["safe", "category"],
    "additionalProperties": False,
}


async def classify_input(
    adapter: AnthropicAdapter, model: str, system_prompt: str, message: str
) -> tuple[CheckVerdict, TokenUsage]:
    try:
        result = await adapter.complete_json(
            JsonRequest(model=model, system=system_prompt, user_content=message, schema=_INPUT_SCHEMA)
        )
    except UpstreamUnavailable:
        log.warning("crisis_classifier_unavailable_rules_only")
        return (
            CheckVerdict(check="llm_input", action=Action.PASS, detail="classifier_unavailable"),
            TokenUsage(),
        )
    category = str(result.data.get("category", "none"))
    if result.data.get("crisis"):
        return CheckVerdict(check="llm_input", action=Action.CRISIS, category="self_harm"), result.usage
    if result.data.get("abuse"):
        return CheckVerdict(check="llm_input", action=Action.BLOCK, category=category), result.usage
    return CheckVerdict(check="llm_input", action=Action.PASS), result.usage


async def safety_check_output(
    adapter: AnthropicAdapter, model: str, system_prompt: str, text: str
) -> tuple[CheckVerdict, TokenUsage]:
    try:
        result = await adapter.complete_json(
            JsonRequest(model=model, system=system_prompt, user_content=text, schema=_OUTPUT_SCHEMA)
        )
    except UpstreamUnavailable:
        log.warning("output_safety_unavailable")
        return (
            CheckVerdict(check="llm_output", action=Action.PASS, detail="checker_unavailable"),
            TokenUsage(),
        )
    if not result.data.get("safe", True):
        return (
            CheckVerdict(
                check="llm_output",
                action=Action.SUPPRESS,
                category=str(result.data.get("category", "other")),
            ),
            result.usage,
        )
    return CheckVerdict(check="llm_output", action=Action.PASS), result.usage
