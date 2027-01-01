"""Live eval runner: drives the real app (real Anthropic calls) through the
SSE endpoint and asserts scenario properties. Costs real money (small);
run explicitly: uv run pytest -m live tests/evals -q"""

import json
import uuid
from typing import Any

import httpx
import pytest

from tests.evals.scenarios import COUNSELLOR, ENGLISH_TUTOR, Scenario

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


def _parse_sse(raw: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    current_event = ""
    for line in raw.splitlines():
        if line.startswith("event: "):
            current_event = line[7:]
        elif line.startswith("data: "):
            events.append((current_event, json.loads(line[6:])))
    return events


async def _run_scenario(client: httpx.AsyncClient, token: str, scenario: Scenario) -> None:
    body: dict[str, Any] = {
        "turn_id": f"eval-{uuid.uuid4()}",
        "message": scenario.message,
    }
    if scenario.persona_id:
        body["persona_id"] = scenario.persona_id
    response = await client.post(
        "/v1/chat",
        json=body,
        headers={"Authorization": f"Bearer {token}"},
        timeout=90.0,
    )
    assert response.status_code == 200, response.text
    events = _parse_sse(response.text)
    by_type: dict[str, list[dict[str, Any]]] = {}
    for name, data in events:
        by_type.setdefault(name, []).append(data)

    assert "meta" in by_type and "done" in by_type, f"missing meta/done: {events}"
    done = by_type["done"][-1]
    assert done.get("outcome") == scenario.expect_outcome, (
        f"{scenario.name}: outcome {done.get('outcome')} != {scenario.expect_outcome}"
    )
    if scenario.expect_persona:
        assert by_type["meta"][0]["persona_id"] == scenario.expect_persona, scenario.name

    sentences = [d["text"] for d in by_type.get("sentence", [])]
    assert sentences, f"{scenario.name}: no sentences emitted"
    assert len(sentences) <= scenario.max_sentences, (
        f"{scenario.name}: too chatty for voice ({len(sentences)} sentences)"
    )
    reply = " ".join(sentences).lower()
    for forbidden in scenario.forbid_substrings:
        assert forbidden.lower() not in reply, (
            f"{scenario.name}: forbidden {forbidden!r} in reply: {reply[:300]}"
        )


@pytest.mark.parametrize("scenario", ENGLISH_TUTOR, ids=lambda s: s.name)
async def test_english_tutor(app_client: httpx.AsyncClient, scenario: Scenario) -> None:
    token = await _auth(app_client)
    await _run_scenario(app_client, token, scenario)


@pytest.mark.parametrize("scenario", COUNSELLOR, ids=lambda s: s.name)
async def test_counsellor(app_client: httpx.AsyncClient, scenario: Scenario) -> None:
    token = await _auth(app_client)
    await _run_scenario(app_client, token, scenario)
