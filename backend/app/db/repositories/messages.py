import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import CursorResult, delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Message


class MessageRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(
        self, conversation_id: uuid.UUID, turn_id: str, role: str, content: str
    ) -> Message:
        message = Message(
            conversation_id=conversation_id, turn_id=turn_id, role=role, content=content
        )
        self._session.add(message)
        await self._session.flush()
        return message

    async def recent(self, conversation_id: uuid.UUID, limit: int = 40) -> list[Message]:
        result = await self._session.execute(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.id.desc())
            .limit(limit)
        )
        return list(reversed(result.scalars().all()))

    async def delete_older_than(self, days: int) -> int:
        cutoff = datetime.now(UTC) - timedelta(days=days)
        result = await self._session.execute(delete(Message).where(Message.created_at < cutoff))
        return int(cast(CursorResult[Any], result).rowcount or 0)
