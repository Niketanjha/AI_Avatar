"""Application settings. All configuration comes from the environment (.env in
dev). Model IDs, prices, budgets, and limits live here — never in code paths."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "dev"

    database_url: str = "postgresql+psycopg://brain:brain@localhost:5432/brain"
    redis_url: str = "redis://localhost:6379/0"

    anthropic_api_key: str = ""

    jwt_secret: str = "dev-only-insecure-secret"
    access_token_ttl_seconds: int = 900
    refresh_token_ttl_seconds: int = 2_592_000

    rate_limit_turns_per_minute: int = 20
    rate_limit_turns_per_day: int = 500
    daily_token_budget: int = 150_000
    max_message_bytes: int = 4096

    retention_messages_days: int = 90
    retention_audit_months: int = 12

    # USD per MTok as [input, output]; cache read/write multipliers applied in pricing.
    # Checked against platform.claude.com/docs/en/about-claude/pricing on 2027-01-01
    # (Haiku 5.5: prompts up to 100K tokens — ours are a few thousand).
    model_prices: dict[str, tuple[float, float]] = {
        "claude-haiku-5-5": (0.10, 0.50),
        "claude-haiku-4-5": (1.0, 5.0),
        "claude-sonnet-5": (2.0, 10.0),
        "claude-opus-4-8": (5.0, 25.0),
    }

    utility_model: str = "claude-haiku-4-5"
    # Where a guardrail/router call is re-sent when the utility model's own
    # safety classifiers decline it (`stop_reason: "refusal"`), so a refusal
    # never silently becomes "check passed". Empty disables the retry.
    utility_refusal_fallback_model: str = "claude-haiku-4-5"
    fallback_models: str = "claude-haiku-4-5"  # comma-separated chain

    # --- Latency levers (each measured with tests/perf/latency_compare.py) ----
    # Start the persona model alongside the input safety check instead of after
    # it. Nothing the model says is emitted until the gate passes. Measured
    # 2027-01-01: first sentence ~0.8-1.0 s sooner on all three personas, same
    # eval passes, same cost per turn.
    speculative_persona_start: bool = True
    # How long an idle connection to Anthropic is kept for reuse. The HTTP
    # client's own default is 5 s — shorter than the pause between two spoken
    # turns, so every turn would re-do the TLS handshake. Measured 2027-01-01:
    # ~0.1 s off the safety check at 120 s.
    anthropic_keepalive_seconds: float = 120.0
    # Strict profile (Counsellor): sentences in the FIRST safety-checked chunk.
    # Later chunks use the profile's chunk size.
    strict_first_chunk_sentences: int = 3
    # Per-persona reply-model override, e.g. {"companion": "claude-haiku-5-5"}.
    # For trying a model without touching the personas table; the permanent
    # choice is a data migration on personas.model_id.
    persona_model_overrides: dict[str, str] = {}

    langsmith_tracing: bool = False
    langsmith_api_key: str = ""
    langsmith_project: str = "avatarllm-brain"

    @property
    def fallback_chain(self) -> list[str]:
        return [m.strip() for m in self.fallback_models.split(",") if m.strip()]

    @property
    def sync_database_url(self) -> str:
        """psycopg URLs work for both sync (Alembic) and async engines."""
        return self.database_url


@lru_cache
def get_settings() -> Settings:
    return Settings()
