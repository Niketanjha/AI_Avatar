import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import ColumnElement, CursorResult, delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import UserMemory


class MemoryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def load(
        self, device_id: uuid.UUID, persona_scope: str | None, limit: int = 20
    ) -> list[UserMemory]:
        """Shared memories plus (optionally) persona-scoped ones, newest first."""
        scope_filter: ColumnElement[bool] = UserMemory.persona_scope.is_(None)
        if persona_scope is not None:
            scope_filter = or_(scope_filter, UserMemory.persona_scope == persona_scope)
        result = await self._session.execute(
            select(UserMemory)
            .where(
                UserMemory.device_id == device_id,
                scope_filter,
                or_(UserMemory.expires_at.is_(None), UserMemory.expires_at > datetime.now(UTC)),
            )
            .order_by(UserMemory.id.desc())
            .limit(limit)
        )
        return list(result.scalars())

    async def add(
        self,
        device_id: uuid.UUID,
        kind: str,
        content: str,
        persona_scope: str | None,
        source_conversation_id: uuid.UUID | None,
    ) -> None:
        exists = await self._session.execute(
            select(UserMemory.id).where(
                UserMemory.device_id == device_id, UserMemory.content == content
            )
        )
        if exists.scalar_one_or_none() is not None:
            return  # naive dedupe: identical note already stored
        self._session.add(
            UserMemory(
                device_id=device_id,
                kind=kind,
                content=content,
                persona_scope=persona_scope,
                source_conversation_id=source_conversation_id,
            )
        )

    async def delete_stale(self, days: int) -> int:
        cutoff = datetime.now(UTC) - timedelta(days=days)
        result = await self._session.execute(
            delete(UserMemory).where(
                or_(
                    UserMemory.created_at < cutoff,
                    UserMemory.expires_at.is_not(None) & (UserMemory.expires_at < datetime.now(UTC)),
                )
            )
        )
        return int(cast(CursorResult[Any], result).rowcount or 0)
