"""LLM-check verdict parsing with a scripted adapter (never mock the SDK)."""

from typing import cast

from app.guardrails import llm_checks
from app.guardrails.verdict import Action
from app.llm.anthropic_adapter import AnthropicAdapter
from tests.fakes import StubAdapter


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
