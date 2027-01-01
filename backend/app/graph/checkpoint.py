"""Postgres checkpointer setup (langgraph-checkpoint-postgres).

Owns its own tables (checkpoints*) — created here via setup(), never touched
by Alembic (ai-workflow-rules migration rules).
"""

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool


def _psycopg_conninfo(sqlalchemy_url: str) -> str:
    return sqlalchemy_url.replace("postgresql+psycopg://", "postgresql://")


class CheckpointManager:
    def __init__(self, database_url: str) -> None:
        self._pool = AsyncConnectionPool(
            _psycopg_conninfo(database_url),
            min_size=1,
            max_size=8,
            open=False,
            kwargs={"autocommit": True, "row_factory": dict_row},
        )
        self.saver = AsyncPostgresSaver(self._pool)  # type: ignore[arg-type]

    async def start(self) -> None:
        await self._pool.open()
        await self.saver.setup()

    async def stop(self) -> None:
        await self._pool.close()

    async def delete_thread(self, thread_id: str) -> None:
        await self.saver.adelete_thread(thread_id)
