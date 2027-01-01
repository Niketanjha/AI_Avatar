import uuid
from typing import Any

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import TutorProgress


class TutorProgressRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, device_id: uuid.UUID) -> TutorProgress | None:
        return await self._session.get(TutorProgress, device_id)

    async def upsert(
        self,
        device_id: uuid.UUID,
        cefr_estimate: str | None,
        new_error_patterns: dict[str, Any],
    ) -> None:
        stmt = insert(TutorProgress).values(
            device_id=device_id,
            cefr_estimate=cefr_estimate,
            error_patterns=new_error_patterns,
            session_count=1,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[TutorProgress.device_id],
            set_={
                "cefr_estimate": stmt.excluded.cefr_estimate,
                "error_patterns": TutorProgress.error_patterns.op("||")(
                    stmt.excluded.error_patterns
                ),
                "session_count": TutorProgress.session_count + 1,
            },
        )
        await self._session.execute(stmt)
