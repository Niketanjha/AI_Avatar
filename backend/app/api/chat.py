from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from app.api.deps import CurrentDeviceId
from app.schemas.chat import ChatRequestBody
from app.services.chat import ChatService

router = APIRouter(tags=["chat"])


@router.post("/chat")
async def chat(body: ChatRequestBody, request: Request, device_id: CurrentDeviceId) -> StreamingResponse:
    service: ChatService = request.app.state.chat_service
    # Pre-checks raise typed errors here → clean JSON 4xx before the stream opens.
    ctx = await service.prepare_turn(device_id, body, request.state.request_id)
    return StreamingResponse(
        service.stream_turn(ctx),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
