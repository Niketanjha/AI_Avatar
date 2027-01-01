from fastapi import APIRouter, Request

from app.api.deps import CurrentDeviceId
from app.schemas.chat import PersonaListResponse, PersonaSummary
from app.services.registry import PersonaRegistry

router = APIRouter(tags=["personas"])


@router.get("/personas", response_model=PersonaListResponse)
async def list_personas(request: Request, device_id: CurrentDeviceId) -> PersonaListResponse:
    registry: PersonaRegistry = request.app.state.registry
    return PersonaListResponse(
        personas=[
            PersonaSummary(id=p.id, display_name=p.display_name) for p in registry.enabled()
        ]
    )
