"""DELETE /v1/me — the delete-my-data endpoint (architecture.md §11).
Wipes every row for the device (FK cascades) plus the LangGraph checkpoint
threads for its conversations. Audit rows are content-free and retained per
the retention policy."""

import uuid

from fastapi import APIRouter, Request
from sqlalchemy import select

from app.api.deps import CurrentDeviceId
from app.audit.service import AuditService
from app.core.logging import get_logger
from app.db.models import Conversation, Device

router = APIRouter(tags=["account"])
log = get_logger(__name__)


@router.delete("/me")
async def delete_me(request: Request, device_id: CurrentDeviceId) -> dict[str, str]:
    db = request.app.state.db
    checkpoints = request.app.state.checkpoints

    async with db.session() as session:
        result = await session.execute(
            select(Conversation.id).where(Conversation.device_id == device_id)
        )
        conversation_ids: list[uuid.UUID] = list(result.scalars())
        device = await session.get(Device, device_id)
        if device is not None:
            await session.delete(device)  # cascades: sessions, convs, messages, memory, progress

    for conversation_id in conversation_ids:
        try:
            await checkpoints.delete_thread(str(conversation_id))
        except Exception:
            log.exception("checkpoint_delete_failed", conversation_id=str(conversation_id))

    audit: AuditService = request.app.state.audit
    await audit.record(
        request_id=request.state.request_id,
        device_id=device_id,
        conversation_id=None,
        turn_id=None,
        persona_id=None,
        model_id=None,
        prompt_version=None,
        outcome="account_deleted",
    )
    return {"status": "deleted"}
