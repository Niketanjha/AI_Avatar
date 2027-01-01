from app.llm.pricing import compute_cost_usd
from app.llm.types import TokenUsage

PRICES: dict[str, tuple[float, float]] = {"model-a": (1.0, 5.0)}


def test_plain_tokens() -> None:
    usage = TokenUsage(input_tokens=1_000_000, output_tokens=1_000_000)
    assert compute_cost_usd("model-a", usage, PRICES) == 6.0


def test_cache_multipliers() -> None:
    usage = TokenUsage(cache_write_tokens=1_000_000, cache_read_tokens=1_000_000)
    # write 1.25x input price + read 0.1x input price
    assert compute_cost_usd("model-a", usage, PRICES) == 1.35


def test_unknown_model_is_zero_not_crash() -> None:
    assert compute_cost_usd("mystery", TokenUsage(input_tokens=100), PRICES) == 0.0
