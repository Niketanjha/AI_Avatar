"""Append-only audit writes (architecture.md §13.3): the row for a turn is
written before the done/error SSE event closes the stream; rows are
content-free. Uses its own DB session so an audit write can never be rolled
back with the request transaction."""

import uuid
from typing import Any

from app.core.logging import get_logger
from app.db.models import AuditLog
from app.db.session import Database

log = get_logger(__name__)


class AuditService:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def record(
        self,
        *,
        request_id: uuid.UUID,
        device_id: uuid.UUID | None,
        conversation_id: uuid.UUID | None,
        turn_id: str | None,
        persona_id: str | None,
        model_id: str | None,
        prompt_version: str | None,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cache_read_tokens: int = 0,
        cache_write_tokens: int = 0,
        cost_usd: float = 0.0,
        latency_first_token_ms: int | None = None,
        latency_total_ms: int | None = None,
        guardrail_verdicts: dict[str, Any] | None = None,
        cache_hit: bool = False,
        outcome: str = "ok",
    ) -> None:
        try:
            async with self._db.session() as session:
                session.add(
                    AuditLog(
                        request_id=request_id,
                        device_id=device_id,
                        conversation_id=conversation_id,
                        turn_id=turn_id,
                        persona_id=persona_id,
                        model_id=model_id,
                        prompt_version=prompt_version,
                        input_tokens=input_tokens,
                        output_tokens=output_tokens,
                        cache_read_tokens=cache_read_tokens,
                        cache_write_tokens=cache_write_tokens,
                        cost_usd=cost_usd,
                        latency_first_token_ms=latency_first_token_ms,
                        latency_total_ms=latency_total_ms,
                        guardrail_verdicts=guardrail_verdicts or {},
                        cache_hit=cache_hit,
                        outcome=outcome,
                    )
                )
        except Exception:
            # Auditing must never take a user turn down, but a failed audit
            # write is a serious signal — log loudly.
            log.exception("audit_write_failed", outcome=outcome, turn_id=turn_id)
