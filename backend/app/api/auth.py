from fastapi import APIRouter

from app.api.deps import DbSession, SettingsDep
from app.schemas.auth import (
    DeviceRegisterRequest,
    DeviceRegisterResponse,
    RefreshRequest,
    TokenRequest,
    TokenResponse,
)
from app.services.auth import AuthService

router = APIRouter(tags=["auth"])


@router.post("/device", response_model=DeviceRegisterResponse)
async def register_device(
    body: DeviceRegisterRequest, session: DbSession, settings: SettingsDep
) -> DeviceRegisterResponse:
    reg = await AuthService(session, settings).register_device(body.platform, body.app_version)
    return DeviceRegisterResponse(device_id=reg.device_id, device_secret=reg.device_secret)


@router.post("/token", response_model=TokenResponse)
async def issue_token(
    body: TokenRequest, session: DbSession, settings: SettingsDep
) -> TokenResponse:
    pair = await AuthService(session, settings).issue_tokens(body.device_id, body.device_secret)
    return TokenResponse(
        access_token=pair.access_token,
        refresh_token=pair.refresh_token,
        expires_in=pair.expires_in,
    )


@router.post("/refresh", response_model=TokenResponse)
async def refresh_token(
    body: RefreshRequest, session: DbSession, settings: SettingsDep
) -> TokenResponse:
    pair = await AuthService(session, settings).refresh(body.refresh_token)
    return TokenResponse(
        access_token=pair.access_token,
        refresh_token=pair.refresh_token,
        expires_in=pair.expires_in,
    )
