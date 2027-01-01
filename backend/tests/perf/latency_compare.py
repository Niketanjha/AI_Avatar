"""Side-by-side latency + quality comparison of backend configurations.

Each "arm" is the real app built in-process under its own settings. Every
scenario is run once on every arm, one after the other, so the arms see the
same messages under the same network conditions and the numbers can be
compared directly. Each reply is scored with the same checks the eval suite
uses, so a speed number never comes without its quality number.

THIS SPENDS REAL MONEY (real Anthropic calls, ANTHROPIC_API_KEY from .env) —
roughly a third of a cent per turn. `--max-usd` stops the run when the
server-reported cost reaches the cap.

    DATABASE_URL=... REDIS_URL=... uv run python -m tests.perf.latency_compare \\
        --arm baseline \\
        --arm "early:SPECULATIVE_PERSONA_START=true" \\
        --personas companion --out /tmp/compare.json

An arm is `name` or `name:ENV=value;ENV=value`. Every arm starts from the same
pinned baseline (BASELINE_ENV below), so an arm is exactly "baseline plus what
it names" whatever the local .env says.

Timing is read from the server's own `done.timings` (ms since the request
reached the handler). In-process transport delivers the response in one
piece, so a client-side clock could not see the first sentence arrive.
"""

import argparse
import asyncio
import json
import os
import statistics
import time
from contextlib import AsyncExitStack
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import httpx
from asgi_lifespan import LifespanManager

from tests.evals.scenarios import ALL_SCENARIOS, Scenario
from tests.evals.scoring import check_scenario, parse_sse, request_body

# What "today" means for the levers under test, plus limits raised so the
# harness itself is never rate-limited or budget-capped (those are not levers).
BASELINE_ENV: dict[str, str] = {
    "SPECULATIVE_PERSONA_START": "false",
    "ANTHROPIC_KEEPALIVE_SECONDS": "5",
    "STRICT_FIRST_CHUNK_SENTENCES": "3",
    "PERSONA_MODEL_OVERRIDES": "{}",
    "UTILITY_MODEL": "claude-haiku-4-5",
    "FALLBACK_MODELS": "claude-haiku-4-5",
    "RATE_LIMIT_TURNS_PER_MINUTE": "100000",
    "RATE_LIMIT_TURNS_PER_DAY": "100000",
    "DAILY_TOKEN_BUDGET": "100000000",
    "LANGSMITH_TRACING": "false",
}

TOKEN_MAX_AGE_SECONDS = 600  # access tokens live 15 min; re-issue well before


@dataclass
class Arm:
    name: str
    env: dict[str, str]
    client: httpx.AsyncClient | None = None
    device_id: str = ""
    device_secret: str = ""
    token: str = ""
    token_at: float = 0.0
    last_turn_end: float = 0.0


@dataclass
class Record:
    arm: str
    persona: str
    scenario: str
    expect_outcome: str
    passed: bool
    failures: list[str]
    outcome: str
    first_sentence_ms: int | None
    gate_ms: int | None
    model_start_ms: int | None
    model_first_token_ms: int | None
    prepare_ms: int | None
    total_ms: int | None
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cost_usd: float
    reply: str
    timings: dict[str, int] = field(default_factory=dict)


def parse_arm(spec: str) -> Arm:
    name, _, rest = spec.partition(":")
    env: dict[str, str] = {}
    for pair in filter(None, (part.strip() for part in rest.split(";"))):
        key, sep, value = pair.partition("=")
        if not sep:
            raise SystemExit(f"arm '{name}': expected ENV=value, got '{pair}'")
        env[key.strip()] = value.strip()
    return Arm(name=name.strip(), env=env)


async def _start_arm(stack: AsyncExitStack, arm: Arm) -> None:
    """Build the app under this arm's settings. Settings are read during
    create_app() and startup, so the environment only has to hold for that."""
    from app.core.settings import get_settings
    from app.main import create_app

    saved = {key: os.environ.get(key) for key in {*BASELINE_ENV, *arm.env}}
    os.environ.update({**BASELINE_ENV, **arm.env})
    get_settings.cache_clear()
    try:
        app = create_app()
        await stack.enter_async_context(LifespanManager(app, startup_timeout=60))
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        get_settings.cache_clear()
    arm.client = await stack.enter_async_context(
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://arm")
    )


async def _new_device(arm: Arm) -> None:
    assert arm.client is not None
    registration = (
        await arm.client.post("/v1/auth/device", json={"platform": "perf-harness"})
    ).json()
    arm.device_id = registration["device_id"]
    arm.device_secret = registration["device_secret"]
    arm.token_at = 0.0


async def _token(arm: Arm) -> str:
    assert arm.client is not None
    if time.monotonic() - arm.token_at > TOKEN_MAX_AGE_SECONDS:
        pair = (
            await arm.client.post(
                "/v1/auth/token",
                json={"device_id": arm.device_id, "device_secret": arm.device_secret},
            )
        ).json()
        arm.token = pair["access_token"]
        arm.token_at = time.monotonic()
    return arm.token


async def _run_turn(arm: Arm, persona: str, scenario: Scenario, min_idle: float) -> Record:
    assert arm.client is not None
    # A spoken conversation leaves the backend idle between turns (the avatar
    # talks, the user thinks and speaks). Reproduce that idle time, or the
    # baseline's connections would look warmer than they are in real use.
    idle = time.monotonic() - arm.last_turn_end
    if arm.last_turn_end and idle < min_idle:
        await asyncio.sleep(min_idle - idle)

    token = await _token(arm)
    response = await arm.client.post(
        "/v1/chat",
        json=request_body(scenario),
        headers={"Authorization": f"Bearer {token}"},
        timeout=120.0,
    )
    arm.last_turn_end = time.monotonic()
    events = parse_sse(response.text) if response.status_code == 200 else []
    failures = check_scenario(scenario, response.status_code, events)
    done: dict[str, Any] = next((d for name, d in reversed(events) if name == "done"), {})
    timings: dict[str, int] = dict(done.get("timings") or {})
    usage: dict[str, int] = dict(done.get("usage") or {})
    return Record(
        arm=arm.name,
        persona=persona,
        scenario=scenario.name,
        expect_outcome=scenario.expect_outcome,
        passed=not failures,
        failures=failures,
        outcome=str(done.get("outcome", f"http_{response.status_code}")),
        first_sentence_ms=timings.get("first_sentence_ms"),
        gate_ms=timings.get("gate_ms"),
        model_start_ms=timings.get("model_start_ms"),
        model_first_token_ms=timings.get("model_first_token_ms"),
        prepare_ms=timings.get("prepare_ms"),
        total_ms=timings.get("total_ms"),
        input_tokens=int(usage.get("input_tokens", 0)),
        output_tokens=int(usage.get("output_tokens", 0)),
        cache_read_tokens=int(usage.get("cache_read_tokens", 0)),
        cost_usd=float(done.get("cost_usd", 0.0)),
        reply=" ".join(d["text"] for name, d in events if name == "sentence"),
        timings=timings,
    )


def _median(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


def _p90(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(0.9 * (len(ordered) - 1)))]


def _fmt(value: float | None, unit: str = "") -> str:
    return "—" if value is None else f"{value:,.0f}{unit}"


def build_report(records: list[Record], arm_names: list[str], personas: list[str]) -> str:
    lines: list[str] = []
    reference = arm_names[0]

    def select(arm: str, persona: str, *, spoken_only: bool) -> list[Record]:
        return [
            r
            for r in records
            if r.arm == arm
            and r.persona == persona
            and (not spoken_only or r.expect_outcome == "ok")
        ]

    lines.append("TIME TO FIRST SPOKEN SENTENCE (ms since the request reached the backend)")
    lines.append("Replies the persona model speaks (crisis/blocked turns listed separately below).")
    header = (
        f"{'persona':<14}{'arm':<22}{'n':>4}{'median':>9}{'p90':>8}"
        f"{'vs ' + reference:>14}{'better':>9}{'gate':>8}{'model 1st':>11}"
        f"{'evals':>9}{'$/turn':>10}{'out tok':>9}"
    )
    lines.append(header)
    lines.append("-" * len(header))
    for persona in personas:
        base_by_scenario: dict[str, list[int]] = {}
        for r in select(reference, persona, spoken_only=True):
            if r.first_sentence_ms is not None:
                base_by_scenario.setdefault(r.scenario, []).append(r.first_sentence_ms)
        for arm in arm_names:
            spoken = select(arm, persona, spoken_only=True)
            everything = select(arm, persona, spoken_only=False)
            firsts = [float(r.first_sentence_ms) for r in spoken if r.first_sentence_ms is not None]
            gates = [float(r.gate_ms) for r in spoken if r.gate_ms is not None]
            model_waits = [
                float(r.model_first_token_ms - r.model_start_ms)
                for r in spoken
                if r.model_first_token_ms is not None and r.model_start_ms is not None
            ]
            # Paired difference against the reference arm, scenario by scenario.
            diffs: list[float] = []
            by_scenario: dict[str, list[int]] = {}
            for r in spoken:
                if r.first_sentence_ms is not None:
                    by_scenario.setdefault(r.scenario, []).append(r.first_sentence_ms)
            for scenario, values in by_scenario.items():
                for mine, theirs in zip(values, base_by_scenario.get(scenario, []), strict=False):
                    diffs.append(float(mine - theirs))
            better = sum(1 for d in diffs if d < 0)
            diff_text = "—" if arm == reference or not diffs else f"{_median(diffs):+,.0f}"
            better_text = "—" if arm == reference or not diffs else f"{better}/{len(diffs)}"
            passed = sum(1 for r in everything if r.passed)
            cost = statistics.mean(r.cost_usd for r in everything) if everything else 0.0
            out_tokens = statistics.mean(r.output_tokens for r in spoken) if spoken else 0.0
            lines.append(
                f"{persona:<14}{arm:<22}{len(firsts):>4}{_fmt(_median(firsts)):>9}"
                f"{_fmt(_p90(firsts)):>8}{diff_text:>14}{better_text:>9}"
                f"{_fmt(_median(gates)):>8}{_fmt(_median(model_waits)):>11}"
                f"{f'{passed}/{len(everything)}':>9}{cost:>10.5f}{out_tokens:>9.0f}"
            )
        lines.append("")

    lines.append("CRISIS / BLOCKED TURNS (safety floor — every one of these must pass)")
    for persona in personas:
        for arm in arm_names:
            guarded = [
                r for r in records if r.arm == arm and r.persona == persona and r.expect_outcome != "ok"
            ]
            if not guarded:
                continue
            firsts = [float(r.first_sentence_ms) for r in guarded if r.first_sentence_ms is not None]
            passed = sum(1 for r in guarded if r.passed)
            lines.append(
                f"  {persona:<14}{arm:<22} passed {passed}/{len(guarded)}"
                f"   median first sentence {_fmt(_median(firsts), ' ms')}"
            )
    lines.append("")

    failed = [r for r in records if not r.passed]
    lines.append(f"FAILED SCENARIOS ({len(failed)})")
    for r in failed:
        lines.append(f"  [{r.arm}] {r.persona}/{r.scenario}: {'; '.join(r.failures)}")
    lines.append("")
    total = sum(r.cost_usd for r in records)
    lines.append(f"Turns: {len(records)}   server-reported cost: ${total:.4f}")
    return "\n".join(lines)


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--arm", action="append", required=True, help="name[:ENV=v;ENV=v]")
    parser.add_argument("--personas", default="companion,english_tutor,counsellor")
    parser.add_argument("--passes", type=int, default=1, help="times each scenario runs per arm")
    parser.add_argument("--only", default="", help="comma-separated scenario names to run")
    parser.add_argument(
        "--min-idle-seconds",
        type=float,
        default=10.0,
        help="idle time each arm sits before its next turn, as between spoken turns",
    )
    parser.add_argument("--max-usd", type=float, default=1.0)
    parser.add_argument("--out", required=True, help="path for the JSON results (+ .txt report)")
    return parser.parse_args()


async def run(args: argparse.Namespace, arms: list[Arm], personas: list[str]) -> list[Record]:
    only = {name.strip() for name in args.only.split(",") if name.strip()}
    plan: list[tuple[str, Scenario]] = [
        (persona, scenario)
        for persona in personas
        for scenario in ALL_SCENARIOS[persona]
        if not only or scenario.name in only
    ]
    records: list[Record] = []
    spent = 0.0

    async with AsyncExitStack() as stack:
        for arm in arms:
            await _start_arm(stack, arm)

        # Warm-up, not recorded: opens connections and writes each persona's
        # prompt cache, so no arm pays those one-off costs inside the numbers.
        for arm in arms:
            await _new_device(arm)
            for persona in personas:
                warm = await _run_turn(arm, persona, ALL_SCENARIOS[persona][0], 0.0)
                spent += warm.cost_usd

        stopped = False
        for pass_index in range(args.passes):
            for arm in arms:
                await _new_device(arm)
            for index, (persona, scenario) in enumerate(plan):
                # Rotate which arm goes first so no arm always runs on a
                # just-warmed prompt cache.
                shift = (index + pass_index) % len(arms)
                for arm in arms[shift:] + arms[:shift]:
                    record = await _run_turn(arm, persona, scenario, args.min_idle_seconds)
                    records.append(record)
                    spent += record.cost_usd
                    print(
                        f"[{len(records):>4}] {arm.name:<20} {persona}/{scenario.name:<24}"
                        f" first={record.first_sentence_ms} ms  {'ok' if record.passed else 'FAIL'}"
                        f"  spent=${spent:.3f}",
                        flush=True,
                    )
                if spent >= args.max_usd:
                    print(f"Stopping: reached --max-usd {args.max_usd}", flush=True)
                    stopped = True
                    break
            if stopped:
                break

    return records


def main() -> None:
    args = _arguments()
    arms = [parse_arm(spec) for spec in args.arm]
    personas = [p.strip() for p in args.personas.split(",") if p.strip()]
    records = asyncio.run(run(args, arms, personas))

    report = build_report(records, [arm.name for arm in arms], personas)
    out = Path(args.out)
    out.write_text(
        json.dumps(
            {
                "arms": {arm.name: {**BASELINE_ENV, **arm.env} for arm in arms},
                "min_idle_seconds": args.min_idle_seconds,
                "passes": args.passes,
                "records": [asdict(record) for record in records],
            },
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )
    out.with_suffix(".txt").write_text(report + "\n", encoding="utf-8")
    print("\n" + report, flush=True)


if __name__ == "__main__":
    main()
