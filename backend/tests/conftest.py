"""Shared fixtures. Integration/live fixtures build the real app (lifespan
included) against the compose Postgres/Redis — run `make up` first."""

from collections.abc import AsyncIterator

import httpx
import pytest
from asgi_lifespan import LifespanManager


@pytest.fixture
async def app_client() -> AsyncIterator[httpx.AsyncClient]:
    from app.main import create_app

    app = create_app()
    async with LifespanManager(app, startup_timeout=30):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            client.app = app  # type: ignore[attr-defined]
            yield client
