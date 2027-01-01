"""Operational metrics (architecture.md §10 observability): aggregates over
audit_logs for the last 24 h — latency percentiles, tokens/cost per persona,
outcome mix, cache hit rate. Unauthenticated like the health endpoints;
aggregates only, no per-user data."""

from typing import Any

from fastapi import APIRouter, Request
from sqlalchemy import text

router = APIRouter(tags=["metrics"])

_OVERALL = text(
    """
    SELECT count(*) AS turns,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_total_ms) AS p50_ms,
           percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_total_ms) AS p95_ms,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_first_token_ms) AS p50_first_token_ms,
           avg(CASE WHEN cache_hit THEN 1.0 ELSE 0.0 END) AS cache_hit_rate
    FROM audit_logs
    WHERE occurred_at > now() - interval '24 hours' AND latency_total_ms IS NOT NULL
    """
)

_PER_PERSONA = text(
    """
    SELECT persona_id, count(*) AS turns,
           sum(input_tokens + output_tokens) AS tokens,
           sum(cost_usd) AS cost_usd
    FROM audit_logs
    WHERE occurred_at > now() - interval '24 hours' AND persona_id IS NOT NULL
    GROUP BY persona_id ORDER BY persona_id
    """
)

_OUTCOMES = text(
    """
    SELECT outcome, count(*) AS turns
    FROM audit_logs
    WHERE occurred_at > now() - interval '24 hours'
    GROUP BY outcome ORDER BY outcome
    """
)


@router.get("/metrics")
async def metrics(request: Request) -> dict[str, Any]:
    async with request.app.state.db.session() as session:
        overall = (await session.execute(_OVERALL)).mappings().one()
        personas = (await session.execute(_PER_PERSONA)).mappings().all()
        outcomes = (await session.execute(_OUTCOMES)).mappings().all()

    total_turns = sum(int(row["turns"]) for row in outcomes) or 1
    guarded = sum(
        int(row["turns"]) for row in outcomes if row["outcome"] in ("blocked", "crisis")
    )
    return {
        "window": "24h",
        "turns": int(overall["turns"] or 0),
        "latency_ms": {
            "p50": float(overall["p50_ms"]) if overall["p50_ms"] is not None else None,
            "p95": float(overall["p95_ms"]) if overall["p95_ms"] is not None else None,
            "p50_first_token": (
                float(overall["p50_first_token_ms"])
                if overall["p50_first_token_ms"] is not None
                else None
            ),
        },
        "cache_hit_rate": (
            round(float(overall["cache_hit_rate"]), 3)
            if overall["cache_hit_rate"] is not None
            else None
        ),
        "guardrail_trigger_rate": round(guarded / total_turns, 3),
        "per_persona": [dict(row) for row in personas],
        "outcomes": [dict(row) for row in outcomes],
    }
