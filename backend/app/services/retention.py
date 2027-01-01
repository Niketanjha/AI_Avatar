"""Scheduled retention deletes (architecture.md §8): messages/checkpoints/
memory on a rolling window; audit rows past their longer window (the DB
trigger only permits deleting audit rows older than the retention interval).
"""

from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import CursorResult, delete, select, text

from app.core.logging import get_logger
from app.core.settings import Settings
from app.db.models import Conversation
from app.db.repositories.memory import MemoryRepository
from app.db.repositories.messages import MessageRepository
from app.db.session import Database
from app.graph.checkpoint import CheckpointManager

log = get_logger(__name__)


class RetentionService:
    def __init__(self, db: Database, checkpoints: CheckpointManager, settings: Settings) -> None:
        self._db = db
        self._checkpoints = checkpoints
        self._settings = settings

    async def sweep(self) -> dict[str, int]:
        days = self._settings.retention_messages_days
        cutoff = datetime.now(UTC) - timedelta(days=days)
        stats = {"messages": 0, "memory": 0, "conversations": 0, "audit": 0}

        async with self._db.session() as session:
            stats["messages"] = await MessageRepository(session).delete_older_than(days)
            stats["memory"] = await MemoryRepository(session).delete_stale(days)
            result = await session.execute(
                select(Conversation.id).where(Conversation.last_turn_at < cutoff)
            )
            stale_conversations = list(result.scalars())

        for conversation_id in stale_conversations:
            try:
                await self._checkpoints.delete_thread(str(conversation_id))
            except Exception:
                log.exception("retention_checkpoint_delete_failed")
        if stale_conversations:
            async with self._db.session() as session:
                result2 = await session.execute(
                    delete(Conversation).where(Conversation.id.in_(stale_conversations))
                )
                stats["conversations"] = int(cast(CursorResult[Any], result2).rowcount or 0)

        # Audit retention — the trigger allows deletes only past the window.
        async with self._db.session() as session:
            try:
                result3 = await session.execute(
                    text("DELETE FROM audit_logs WHERE occurred_at < now() - interval '12 months'")
                )
                stats["audit"] = int(cast(CursorResult[Any], result3).rowcount or 0)
            except Exception:
                # Nothing old enough (trigger refuses) — expected most sweeps.
                pass

        log.info("retention_sweep_complete", **stats)
        return stats
