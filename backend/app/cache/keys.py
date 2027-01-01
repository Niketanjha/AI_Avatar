"""Redis key conventions — one place, so keys never collide or drift."""

import uuid
from datetime import UTC, datetime


def idempotency(device_id: uuid.UUID, turn_id: str) -> str:
    return f"idem:{device_id}:{turn_id}"


def rate_minute(device_id: uuid.UUID, now: datetime | None = None) -> str:
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%d%H%M")
    return f"rl:min:{device_id}:{stamp}"


def rate_day(device_id: uuid.UUID, now: datetime | None = None) -> str:
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%d")
    return f"rl:day:{device_id}:{stamp}"


def budget_day(device_id: uuid.UUID, now: datetime | None = None) -> str:
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%d")
    return f"budget:{device_id}:{stamp}"
