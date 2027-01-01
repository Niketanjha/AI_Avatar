"""Full auth flow over the real app: register → token → authed call →
refresh rotation → reuse detection revokes the family."""

import httpx
import pytest

pytestmark = pytest.mark.integration


async def test_register_token_refresh_reuse(app_client: httpx.AsyncClient) -> None:
    # Register
    response = await app_client.post(
        "/v1/auth/device", json={"platform": "android", "app_version": "test"}
    )
    assert response.status_code == 200
    registration = response.json()
    assert "device_id" in registration and "device_secret" in registration

    # Wrong secret rejected
    bad = await app_client.post(
        "/v1/auth/token",
        json={"device_id": registration["device_id"], "device_secret": "nope"},
    )
    assert bad.status_code == 401

    # Token
    token_response = await app_client.post(
        "/v1/auth/token",
        json={
            "device_id": registration["device_id"],
            "device_secret": registration["device_secret"],
        },
    )
    assert token_response.status_code == 200
    pair = token_response.json()

    # Authed endpoint works; unauthed rejected
    personas = await app_client.get(
        "/v1/personas", headers={"Authorization": f"Bearer {pair['access_token']}"}
    )
    assert personas.status_code == 200
    ids = {p["id"] for p in personas.json()["personas"]}
    assert {"english_tutor", "counsellor"} <= ids
    assert (await app_client.get("/v1/personas")).status_code == 401

    # Refresh rotation
    refreshed = await app_client.post(
        "/v1/auth/refresh", json={"refresh_token": pair["refresh_token"]}
    )
    assert refreshed.status_code == 200
    new_pair = refreshed.json()
    assert new_pair["refresh_token"] != pair["refresh_token"]

    # Reusing the rotated (old) token → 401 and revokes the family
    reuse = await app_client.post(
        "/v1/auth/refresh", json={"refresh_token": pair["refresh_token"]}
    )
    assert reuse.status_code == 401

    # The new token was revoked along with the family
    after_reuse = await app_client.post(
        "/v1/auth/refresh", json={"refresh_token": new_pair["refresh_token"]}
    )
    assert after_reuse.status_code == 401


async def test_health_endpoints(app_client: httpx.AsyncClient) -> None:
    assert (await app_client.get("/healthz")).json()["status"] == "ok"
    ready = await app_client.get("/readyz")
    assert ready.status_code == 200
    assert ready.json()["checks"] == {"postgres": "ok", "redis": "ok", "registry": "ok"}


async def test_metrics_shape(app_client: httpx.AsyncClient) -> None:
    metrics = (await app_client.get("/metrics")).json()
    assert metrics["window"] == "24h"
    assert "latency_ms" in metrics and "per_persona" in metrics
