"""Per-model request shaping. Wrong here means either a 400 from the API or a
model that silently thinks before it speaks (a slower first word)."""

from app.llm.anthropic_adapter import _thinking_and_output_config


def test_haiku_4_5_gets_no_thinking_or_effort_params() -> None:
    # It rejects `adaptive` and effort outright.
    assert _thinking_and_output_config("claude-haiku-4-5", None) == {}
    assert _thinking_and_output_config("claude-haiku-4-5", "low") == {}


def test_models_that_think_by_default_have_it_turned_off_on_the_fast_path() -> None:
    for model in ("claude-haiku-5-5", "claude-sonnet-5"):
        assert _thinking_and_output_config(model, None) == {"thinking": {"type": "disabled"}}


def test_configured_effort_runs_adaptive_thinking() -> None:
    assert _thinking_and_output_config("claude-sonnet-5", "low") == {
        "thinking": {"type": "adaptive"},
        "output_config": {"effort": "low"},
    }
