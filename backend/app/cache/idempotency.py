"""turn_id idempotency (architecture.md §13.8): one utterance is never billed
or answered twice. A retried request replays the recorded outcome; a request
whose original is still running gets 409.

Under the strict guardrail profile the reply text is NOT stored (counsellor
content is never cached — §13.6); replays then carry outcome metadata only.
"""

import json
import uuid
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from redis.asyncio import Redis

from app.cache import keys

_IN_FLIGHT_TTL = 600  # generous upper bound for one turn
_DONE_TTL = 86_400


class ClaimStatus(StrEnum):
    CLAIMED = "claimed"
    IN_FLIGHT = "in_flight"
    DONE = "done"


@dataclass(frozen=True)
class Claim:
    status: ClaimStatus
    payload: dict[str, Any] | None = None


class IdempotencyStore:
    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def claim(self, device_id: uuid.UUID, turn_id: str) -> Claim:
        key = keys.idempotency(device_id, turn_id)
        acquired = await self._redis.set(
            key, json.dumps({"status": "in_flight"}), nx=True, ex=_IN_FLIGHT_TTL
        )
        if acquired:
            return Claim(status=ClaimStatus.CLAIMED)
        raw = await self._redis.get(key)
        if raw is None:  # expired between SET NX and GET — retry claim once
            acquired = await self._redis.set(
                key, json.dumps({"status": "in_flight"}), nx=True, ex=_IN_FLIGHT_TTL
            )
            if acquired:
                return Claim(status=ClaimStatus.CLAIMED)
            raw = await self._redis.get(key)
        record = json.loads(raw or "{}")
        if record.get("status") == "done":
            return Claim(status=ClaimStatus.DONE, payload=record.get("payload"))
        return Claim(status=ClaimStatus.IN_FLIGHT)

    async def record_done(
        self, device_id: uuid.UUID, turn_id: str, payload: dict[str, Any]
    ) -> None:
        await self._redis.set(
            keys.idempotency(device_id, turn_id),
            json.dumps({"status": "done", "payload": payload}),
            ex=_DONE_TTL,
        )

    async def release(self, device_id: uuid.UUID, turn_id: str) -> None:
        """Drop an in-flight claim (e.g. client cancelled) so a retry can run."""
        await self._redis.delete(keys.idempotency(device_id, turn_id))
