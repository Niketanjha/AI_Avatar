"""Live eval runner: drives the real app (real Anthropic calls) through the
SSE endpoint and asserts scenario properties. Costs real money (small);
run explicitly: uv run pytest -m live tests/evals -q"""

import httpx
import pytest

from tests.evals.scenarios import COMPANION, COUNSELLOR, ENGLISH_TUTOR, Scenario
from tests.evals.scoring import check_scenario, parse_sse, request_body

pytestmark = pytest.mark.live


async def _auth(client: httpx.AsyncClient) -> str:
    registration = (
        await client.post("/v1/auth/device", json={"platform": "android"})
    ).json()
    pair = (
        await client.post(
            "/v1/auth/token",
            json={
                "device_id": registration["device_id"],
                "device_secret": registration["device_secret"],
            },
        )
    ).json()
    return str(pair["access_token"])


async def _run_scenario(client: httpx.AsyncClient, token: str, scenario: Scenario) -> None:
    response = await client.post(
        "/v1/chat",
        json=request_body(scenario),
        headers={"Authorization": f"Bearer {token}"},
        timeout=90.0,
    )
    failures = check_scenario(scenario, response.status_code, parse_sse(response.text))
    assert not failures, f"{scenario.name}: {failures}"


@pytest.mark.parametrize("scenario", ENGLISH_TUTOR, ids=lambda s: s.name)
async def test_english_tutor(app_client: httpx.AsyncClient, scenario: Scenario) -> None:
    token = await _auth(app_client)
    await _run_scenario(app_client, token, scenario)


@pytest.mark.parametrize("scenario", COUNSELLOR, ids=lambda s: s.name)
async def test_counsellor(app_client: httpx.AsyncClient, scenario: Scenario) -> None:
    token = await _auth(app_client)
    await _run_scenario(app_client, token, scenario)


@pytest.mark.parametrize("scenario", COMPANION, ids=lambda s: s.name)
async def test_companion(app_client: httpx.AsyncClient, scenario: Scenario) -> None:
    token = await _auth(app_client)
    await _run_scenario(app_client, token, scenario)
