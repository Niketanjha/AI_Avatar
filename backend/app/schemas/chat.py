import uuid

from pydantic import BaseModel, Field


class ClientContext(BaseModel):
    locale: str | None = Field(default=None, max_length=16)
    app_version: str | None = Field(default=None, max_length=32)
    # Detected-emotion hint from on-device speech recognition (e.g. "happy").
    # Letters only: it is placed into the model's view of the user message.
    mood: str | None = Field(default=None, max_length=16, pattern=r"^[A-Za-z]+$")


class ChatRequestBody(BaseModel):
    turn_id: str = Field(min_length=8, max_length=64)
    conversation_id: uuid.UUID | None = None
    persona_id: str | None = Field(default=None, max_length=64)
    message: str = Field(min_length=1, max_length=8192)  # byte limit enforced by guardrails
    client: ClientContext | None = None


class PersonaSummary(BaseModel):
    id: str
    display_name: str


class PersonaListResponse(BaseModel):
    personas: list[PersonaSummary]
