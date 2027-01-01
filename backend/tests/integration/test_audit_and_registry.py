"""Audit append-only trigger and registry loading against the real database."""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.audit.service import AuditService
from app.core.settings import get_settings
from app.db.session import Database
from app.services.registry import PersonaRegistry

pytestmark = pytest.mark.integration


@pytest.fixture
async def db() -> Database:
    return Database(get_settings().database_url)


async def test_audit_rows_are_immutable(db: Database) -> None:
    audit = AuditService(db)
    request_id = uuid.uuid4()
    await audit.record(
        request_id=request_id,
        device_id=None,
        conversation_id=None,
        turn_id="itest-immutable",
        persona_id=None,
        model_id=None,
        prompt_version=None,
        outcome="itest",
    )
    async with db.session() as session:
        with pytest.raises(DBAPIError, match="append-only"):
            await session.execute(
                text("UPDATE audit_logs SET outcome='tampered' WHERE turn_id='itest-immutable'")
            )
    async with db.session() as session:
        with pytest.raises(DBAPIError, match="append-only"):
            await session.execute(
                text("DELETE FROM audit_logs WHERE turn_id='itest-immutable'")
            )
    await db.dispose()


async def test_registry_loads_seeded_personas(db: Database) -> None:
    registry = PersonaRegistry()
    async with db.session() as session:
        await registry.load(session)
    assert registry.loaded
    tutor = registry.get("english_tutor")
    assert tutor is not None and tutor.model_id and tutor.system_prompt
    counsellor = registry.get("counsellor")
    assert counsellor is not None
    assert counsellor.guardrail_profile == "strict"
    assert counsellor.memory_policy == "minimal"
    assert registry.system_prompt("crisis")
    await db.dispose()


async def test_registry_fails_loudly_on_missing_prompt(db: Database) -> None:
    registry = PersonaRegistry()
    async with db.session() as session:
        await session.execute(
            text(
                "INSERT INTO personas (id, display_name, routing_description, model_id,"
                " prompt_version, enabled) VALUES ('ghost', 'Ghost', 'x', 'claude-sonnet-5',"
                " 'v999', false)"
            )
        )
        with pytest.raises(FileNotFoundError, match="ghost"):
            await registry.load(session)
        await session.rollback()
    await db.dispose()
