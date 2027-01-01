import uuid
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Device


class DeviceRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, secret_hash: str, platform: str, app_version: str | None) -> Device:
        device = Device(
            device_secret_hash=secret_hash, platform=platform, app_version=app_version
        )
        self._session.add(device)
        await self._session.flush()
        return device

    async def get(self, device_id: uuid.UUID) -> Device | None:
        return await self._session.get(Device, device_id)

    async def get_active(self, device_id: uuid.UUID) -> Device | None:
        result = await self._session.execute(
            select(Device).where(Device.id == device_id, Device.status == "active")
        )
        return result.scalar_one_or_none()

    async def touch(self, device_id: uuid.UUID) -> None:
        await self._session.execute(
            update(Device).where(Device.id == device_id).values(last_seen_at=datetime.now(UTC))
        )
