import uuid

from pydantic import BaseModel, Field


class DeviceRegisterRequest(BaseModel):
    platform: str = Field(default="android", max_length=32)
    app_version: str | None = Field(default=None, max_length=32)


class DeviceRegisterResponse(BaseModel):
    device_id: uuid.UUID
    device_secret: str


class TokenRequest(BaseModel):
    device_id: uuid.UUID
    device_secret: str


class RefreshRequest(BaseModel):
    refresh_token: str


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
