"""Cost computation from usage times the configured price table.
Prices live in settings (config), never here (never-do list)."""

from app.llm.types import TokenUsage

CACHE_READ_MULTIPLIER = 0.1
CACHE_WRITE_MULTIPLIER = 1.25


def compute_cost_usd(model_id: str, usage: TokenUsage, prices: dict[str, tuple[float, float]]) -> float:
    price = prices.get(model_id)
    if price is None:
        return 0.0
    input_price, output_price = price
    cost = (
        usage.input_tokens * input_price
        + usage.cache_write_tokens * input_price * CACHE_WRITE_MULTIPLIER
        + usage.cache_read_tokens * input_price * CACHE_READ_MULTIPLIER
        + usage.output_tokens * output_price
    ) / 1_000_000
    return round(cost, 6)
