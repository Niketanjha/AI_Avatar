import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Conversation


class ConversationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, device_id: uuid.UUID, persona_id: str) -> Conversation:
        conversation = Conversation(device_id=device_id, persona_id=persona_id)
        self._session.add(conversation)
        await self._session.flush()
        return conversation

    async def get_for_device(
        self, conversation_id: uuid.UUID, device_id: uuid.UUID
    ) -> Conversation | None:
        result = await self._session.execute(
            select(Conversation).where(
                Conversation.id == conversation_id, Conversation.device_id == device_id
            )
        )
        return result.scalar_one_or_none()

    async def set_persona(self, conversation_id: uuid.UUID, persona_id: str) -> None:
        await self._session.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(persona_id=persona_id)
        )

    async def touch(self, conversation_id: uuid.UUID) -> None:
        await self._session.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(last_turn_at=datetime.now(UTC), status="active")
        )

    async def flag(self, conversation_id: uuid.UUID) -> None:
        await self._session.execute(
            update(Conversation).where(Conversation.id == conversation_id).values(flagged=True)
        )

    async def list_idle_active(self, idle_minutes: int, limit: int = 20) -> list[Conversation]:
        cutoff = datetime.now(UTC) - timedelta(minutes=idle_minutes)
        result = await self._session.execute(
            select(Conversation)
            .where(Conversation.status == "active", Conversation.last_turn_at < cutoff)
            .limit(limit)
        )
        return list(result.scalars())

    async def set_status(self, conversation_id: uuid.UUID, status: str) -> None:
        await self._session.execute(
            update(Conversation).where(Conversation.id == conversation_id).values(status=status)
        )
