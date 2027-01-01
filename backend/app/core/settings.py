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
    model_prices: dict[str, tuple[float, float]] = {
        "claude-haiku-4-5": (1.0, 5.0),
        "claude-sonnet-5": (3.0, 15.0),
        "claude-opus-4-8": (5.0, 25.0),
    }

    utility_model: str = "claude-haiku-4-5"
    fallback_models: str = "claude-haiku-4-5"  # comma-separated chain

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
