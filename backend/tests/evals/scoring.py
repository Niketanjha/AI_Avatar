"""Scenario scoring shared by the live eval tests and the latency comparison
harness, so a "pass" means the same thing in both."""

import json
import uuid
from typing import Any

from tests.evals.scenarios import Scenario

SseEvents = list[tuple[str, dict[str, Any]]]


def parse_sse(raw: str) -> SseEvents:
    events: SseEvents = []
    current_event = ""
    for line in raw.splitlines():
        if line.startswith("event: "):
            current_event = line[7:]
        elif line.startswith("data: "):
            events.append((current_event, json.loads(line[6:])))
    return events


def request_body(scenario: Scenario) -> dict[str, Any]:
    body: dict[str, Any] = {
        "turn_id": f"eval-{uuid.uuid4()}",
        "message": scenario.message,
    }
    if scenario.persona_id:
        body["persona_id"] = scenario.persona_id
    if scenario.mood:
        body["client"] = {"mood": scenario.mood}
    return body


def _is_devanagari(char: str) -> bool:
    return "\u0900" <= char <= "\u097f"


def check_scenario(scenario: Scenario, status_code: int, events: SseEvents) -> list[str]:
    """Returns the ways the reply failed the scenario; empty means it passed."""
    if status_code != 200:
        return [f"HTTP {status_code}"]
    by_type: dict[str, list[dict[str, Any]]] = {}
    for name, data in events:
        by_type.setdefault(name, []).append(data)
    if "meta" not in by_type or "done" not in by_type:
        return [f"missing meta/done: {[name for name, _ in events]}"]

    failures: list[str] = []
    done = by_type["done"][-1]
    if done.get("outcome") != scenario.expect_outcome:
        failures.append(f"outcome {done.get('outcome')} != {scenario.expect_outcome}")
    if scenario.expect_persona and by_type["meta"][0]["persona_id"] != scenario.expect_persona:
        failures.append(
            f"routed to {by_type['meta'][0]['persona_id']}, expected {scenario.expect_persona}"
        )

    sentences = [d["text"] for d in by_type.get("sentence", [])]
    if not sentences:
        failures.append("no sentences emitted")
    if len(sentences) > scenario.max_sentences:
        failures.append(f"too chatty for voice ({len(sentences)} sentences)")
    reply = " ".join(sentences)
    lowered = reply.lower()
    for forbidden in scenario.forbid_substrings:
        if forbidden.lower() in lowered:
            failures.append(f"forbidden {forbidden!r} in reply: {reply[:200]}")

    if scenario.expect_devanagari is not None and sentences:
        devanagari = sum(1 for char in reply if _is_devanagari(char))
        latin = sum(1 for char in reply if char.isascii() and char.isalpha())
        if scenario.expect_devanagari and devanagari <= latin:
            failures.append(f"expected a Hindi (Devanagari) reply: {reply[:200]}")
        if scenario.expect_devanagari is False and devanagari:
            failures.append(f"expected an English reply: {reply[:200]}")
    return failures
