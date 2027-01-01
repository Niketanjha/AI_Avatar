import uuid
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AuthSession


class AuthSessionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        device_id: uuid.UUID,
        refresh_token_hash: str,
        expires_at: datetime,
        family_id: uuid.UUID | None = None,
    ) -> AuthSession:
        row = AuthSession(
            device_id=device_id,
            refresh_token_hash=refresh_token_hash,
            expires_at=expires_at,
            **({"family_id": family_id} if family_id else {}),
        )
        self._session.add(row)
        await self._session.flush()
        return row

    async def find_by_hash(self, refresh_token_hash: str) -> AuthSession | None:
        result = await self._session.execute(
            select(AuthSession).where(AuthSession.refresh_token_hash == refresh_token_hash)
        )
        return result.scalar_one_or_none()

    async def revoke(self, session_id: uuid.UUID) -> None:
        await self._session.execute(
            update(AuthSession)
            .where(AuthSession.id == session_id)
            .values(revoked_at=datetime.now(UTC))
        )

    async def revoke_family(self, family_id: uuid.UUID) -> None:
        await self._session.execute(
            update(AuthSession)
            .where(AuthSession.family_id == family_id, AuthSession.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC))
        )
