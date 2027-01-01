"""Device registration and the JWT flow (architecture.md §10):
register → device_secret (hashed at rest) → short-lived access JWT + rotating
refresh token with reuse detection (reuse revokes the whole session family).
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AuthError, RefreshReuseError
from app.core.security import generate_token, hash_token, issue_access_token
from app.core.settings import Settings
from app.db.repositories.auth_sessions import AuthSessionRepository
from app.db.repositories.devices import DeviceRepository


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    refresh_token: str
    expires_in: int


@dataclass(frozen=True)
class Registration:
    device_id: uuid.UUID
    device_secret: str


class AuthService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self._session = session
        self._devices = DeviceRepository(session)
        self._sessions = AuthSessionRepository(session)
        self._settings = settings

    async def register_device(self, platform: str, app_version: str | None) -> Registration:
        secret = generate_token()
        device = await self._devices.create(hash_token(secret), platform, app_version)
        return Registration(device_id=device.id, device_secret=secret)

    async def issue_tokens(self, device_id: uuid.UUID, device_secret: str) -> TokenPair:
        device = await self._devices.get_active(device_id)
        if device is None or device.device_secret_hash != hash_token(device_secret):
            raise AuthError("unknown device or bad secret")
        await self._devices.touch(device_id)
        return await self._new_pair(device_id, family_id=None)

    async def refresh(self, refresh_token: str) -> TokenPair:
        row = await self._sessions.find_by_hash(hash_token(refresh_token))
        if row is None:
            raise AuthError("unknown refresh token")
        if row.revoked_at is not None:
            # Reuse of a rotated token — assume theft, kill the family. The
            # revocation must survive the exception we're about to raise (the
            # request session rolls back on error), so commit it explicitly.
            await self._sessions.revoke_family(row.family_id)
            await self._session.commit()
            raise RefreshReuseError("rotated refresh token replayed")
        if row.expires_at.replace(tzinfo=UTC) < datetime.now(UTC):
            raise AuthError("refresh token expired")
        device = await self._devices.get_active(row.device_id)
        if device is None:
            raise AuthError("device inactive")
        await self._sessions.revoke(row.id)
        return await self._new_pair(row.device_id, family_id=row.family_id)

    async def _new_pair(self, device_id: uuid.UUID, family_id: uuid.UUID | None) -> TokenPair:
        refresh = generate_token()
        await self._sessions.create(
            device_id=device_id,
            refresh_token_hash=hash_token(refresh),
            expires_at=datetime.now(UTC)
            + timedelta(seconds=self._settings.refresh_token_ttl_seconds),
            family_id=family_id,
        )
        access = issue_access_token(
            device_id, self._settings.jwt_secret, self._settings.access_token_ttl_seconds
        )
        return TokenPair(
            access_token=access,
            refresh_token=refresh,
            expires_in=self._settings.access_token_ttl_seconds,
        )
