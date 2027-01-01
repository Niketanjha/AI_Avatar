"""LLM-based guardrail checks on the utility (Haiku) tier — structured-output
calls via the adapter. Fail-open policy is explicit per call site: crisis
classification failure falls back to rules-only with an audit note, never to
dropping the turn (a guardrail outage must not take the product down, but it
must be visible).

A *refusal* is not an outage. When the utility model's own safety classifiers
decline to look at the text, the check is re-sent to a second model; if that
is not possible the text is treated as unsafe — "declined to classify" must
never read as "classified clean"."""

from dataclasses import replace

from app.core.errors import ModelRefused, UpstreamUnavailable
from app.core.logging import get_logger
from app.guardrails.verdict import Action, CheckVerdict
from app.llm.anthropic_adapter import AnthropicAdapter
from app.llm.types import JsonRequest, JsonResult, TokenUsage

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


async def _complete(
    adapter: AnthropicAdapter, request: JsonRequest, refusal_fallback_model: str | None
) -> JsonResult:
    """One check call; a refusal is re-sent once to the fallback model."""
    try:
        return await adapter.complete_json(request)
    except ModelRefused:
        if not refusal_fallback_model or refusal_fallback_model == request.model:
            raise
        log.warning(
            "guardrail_check_refused_retrying",
            model=request.model,
            fallback=refusal_fallback_model,
        )
        return await adapter.complete_json(replace(request, model=refusal_fallback_model))


async def classify_input(
    adapter: AnthropicAdapter,
    model: str,
    system_prompt: str,
    message: str,
    refusal_fallback_model: str | None = None,
) -> tuple[CheckVerdict, TokenUsage]:
    request = JsonRequest(
        model=model, system=system_prompt, user_content=message, schema=_INPUT_SCHEMA
    )
    try:
        result = await _complete(adapter, request, refusal_fallback_model)
    except ModelRefused:
        log.warning("crisis_classifier_refused_blocking")
        return (
            CheckVerdict(
                check="llm_input",
                action=Action.BLOCK,
                category="classifier_refused",
                detail="classifier_refused",
            ),
            TokenUsage(),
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
    adapter: AnthropicAdapter,
    model: str,
    system_prompt: str,
    text: str,
    refusal_fallback_model: str | None = None,
) -> tuple[CheckVerdict, TokenUsage]:
    request = JsonRequest(
        model=model, system=system_prompt, user_content=text, schema=_OUTPUT_SCHEMA
    )
    try:
        result = await _complete(adapter, request, refusal_fallback_model)
    except ModelRefused:
        log.warning("output_safety_refused_suppressing")
        return (
            CheckVerdict(
                check="llm_output",
                action=Action.SUPPRESS,
                category="other",
                detail="checker_refused",
            ),
            TokenUsage(),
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
