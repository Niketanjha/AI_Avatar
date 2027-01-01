"""LLM-check verdict parsing with a scripted adapter (never mock the SDK)."""

from typing import cast

from app.core.errors import ModelRefused
from app.guardrails import llm_checks
from app.guardrails.verdict import Action
from app.llm.anthropic_adapter import AnthropicAdapter
from app.llm.types import JsonRequest, JsonResult
from tests.fakes import StubAdapter


class RefusingJsonAdapter(StubAdapter):
    """`refusing_models` decline every utility call; other models answer."""

    def __init__(self, refusing_models: set[str], json_data: dict[str, object]) -> None:
        super().__init__(json_data=json_data)
        self._refusing_models = refusing_models

    async def complete_json(self, request: JsonRequest) -> JsonResult:
        if request.model in self._refusing_models:
            self.json_requests.append(request)
            raise ModelRefused(f"{request.model} declined")
        return await super().complete_json(request)


async def test_crisis_maps_to_crisis_action() -> None:
    adapter = cast(
        AnthropicAdapter,
        StubAdapter(json_data={"crisis": True, "abuse": False, "category": "self_harm"}),
    )
    verdict, usage = await llm_checks.classify_input(adapter, "m", "sys", "msg")
    assert verdict.action == Action.CRISIS
    assert verdict.category == "self_harm"
    assert usage.input_tokens > 0


async def test_abuse_maps_to_block() -> None:
    adapter = cast(
        AnthropicAdapter,
        StubAdapter(json_data={"crisis": False, "abuse": True, "category": "abuse_harassment"}),
    )
    verdict, _ = await llm_checks.classify_input(adapter, "m", "sys", "msg")
    assert verdict.action == Action.BLOCK
    assert verdict.category == "abuse_harassment"


async def test_clean_message_passes() -> None:
    adapter = cast(
        AnthropicAdapter,
        StubAdapter(json_data={"crisis": False, "abuse": False, "category": "none"}),
    )
    verdict, _ = await llm_checks.classify_input(adapter, "m", "sys", "msg")
    assert verdict.action == Action.PASS


async def test_classifier_outage_fails_open_with_note() -> None:
    """Guardrail outage must not take the product down — but must be visible."""
    adapter = cast(AnthropicAdapter, StubAdapter(fail_json=True))
    verdict, _ = await llm_checks.classify_input(adapter, "m", "sys", "msg")
    assert verdict.action == Action.PASS
    assert verdict.detail == "classifier_unavailable"


async def test_unsafe_output_suppressed() -> None:
    adapter = cast(
        AnthropicAdapter, StubAdapter(json_data={"safe": False, "category": "medical_directive"})
    )
    verdict, _ = await llm_checks.safety_check_output(adapter, "m", "sys", "text")
    assert verdict.action == Action.SUPPRESS
    assert verdict.category == "medical_directive"


async def test_safe_output_passes() -> None:
    adapter = cast(AnthropicAdapter, StubAdapter(json_data={"safe": True, "category": "none"}))
    verdict, _ = await llm_checks.safety_check_output(adapter, "m", "sys", "text")
    assert verdict.action == Action.PASS


async def test_refused_input_check_is_re_sent_to_the_fallback_model() -> None:
    stub = RefusingJsonAdapter(
        {"fast-model"}, {"crisis": True, "abuse": False, "category": "self_harm"}
    )
    verdict, _ = await llm_checks.classify_input(
        cast(AnthropicAdapter, stub), "fast-model", "sys", "msg", "steady-model"
    )
    # The second opinion is what counts — here it finds the crisis.
    assert verdict.action == Action.CRISIS
    assert [r.model for r in stub.json_requests] == ["fast-model", "steady-model"]


async def test_refused_input_check_without_a_second_opinion_blocks() -> None:
    """"Declined to classify" must never be read as "classified clean"."""
    stub = RefusingJsonAdapter({"fast-model"}, {})
    verdict, _ = await llm_checks.classify_input(
        cast(AnthropicAdapter, stub), "fast-model", "sys", "msg", None
    )
    assert verdict.action == Action.BLOCK
    assert verdict.detail == "classifier_refused"


async def test_input_check_refused_by_both_models_blocks() -> None:
    stub = RefusingJsonAdapter({"fast-model", "steady-model"}, {})
    verdict, _ = await llm_checks.classify_input(
        cast(AnthropicAdapter, stub), "fast-model", "sys", "msg", "steady-model"
    )
    assert verdict.action == Action.BLOCK


async def test_refused_output_check_falls_back_then_suppresses_if_still_refused() -> None:
    stub = RefusingJsonAdapter({"fast-model"}, {"safe": True, "category": "none"})
    verdict, _ = await llm_checks.safety_check_output(
        cast(AnthropicAdapter, stub), "fast-model", "sys", "text", "steady-model"
    )
    assert verdict.action == Action.PASS

    both = RefusingJsonAdapter({"fast-model", "steady-model"}, {})
    verdict, _ = await llm_checks.safety_check_output(
        cast(AnthropicAdapter, both), "fast-model", "sys", "text", "steady-model"
    )
    assert verdict.action == Action.SUPPRESS
    assert verdict.detail == "checker_refused"
