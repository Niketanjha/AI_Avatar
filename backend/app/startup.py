"""Service wiring — everything app.state holds is constructed here, and the
background loops (summarization, retention) live and die with the app."""

import asyncio
from typing import Any

from fastapi import FastAPI

from app.audit.service import AuditService
from app.cache.idempotency import IdempotencyStore
from app.cache.ratelimit import RateLimiter
from app.core.logging import get_logger
from app.core.settings import Settings
from app.graph.checkpoint import CheckpointManager
from app.graph.supervisor import build_graph
from app.guardrails.engine import GuardrailEngine
from app.llm.anthropic_adapter import AnthropicAdapter
from app.services.budget import BudgetService
from app.services.chat import ChatService
from app.services.memory import MemoryService
from app.services.registry import PersonaRegistry
from app.services.retention import RetentionService

log = get_logger(__name__)

SUMMARIZER_INTERVAL_SECONDS = 600
RETENTION_INTERVAL_SECONDS = 86_400


async def init_services(app: FastAPI) -> None:
    settings: Settings = app.state.settings

    adapter = AnthropicAdapter(
        settings.anthropic_api_key, keepalive_seconds=settings.anthropic_keepalive_seconds
    )
    app.state.adapter = adapter

    registry = PersonaRegistry()
    async with app.state.db.session() as session:
        await registry.load(session, settings.persona_model_overrides)
    app.state.registry = registry

    engine = GuardrailEngine(
        adapter,
        settings.utility_model,
        registry.system_prompt("crisis"),
        registry.system_prompt("safety"),
        settings.utility_refusal_fallback_model or None,
    )
    app.state.guardrails = engine

    checkpoints = CheckpointManager(settings.database_url)
    await checkpoints.start()
    app.state.checkpoints = checkpoints
    app.state.checkpointer = checkpoints.saver

    graph = build_graph(registry, engine, adapter, settings, checkpoints.saver)
    app.state.graph = graph

    audit = AuditService(app.state.db)
    app.state.audit = audit

    memory = MemoryService(app.state.db, adapter, registry, settings.utility_model)
    app.state.memory = memory

    app.state.chat_service = ChatService(
        db=app.state.db,
        registry=registry,
        graph=graph,
        engine=engine,
        audit=audit,
        idempotency=IdempotencyStore(app.state.redis),
        rate_limiter=RateLimiter(
            app.state.redis,
            settings.rate_limit_turns_per_minute,
            settings.rate_limit_turns_per_day,
        ),
        budget=BudgetService(app.state.redis, settings.daily_token_budget),
        memory=memory,
        settings=settings,
    )

    retention = RetentionService(app.state.db, checkpoints, settings)
    app.state.background_tasks = [
        asyncio.create_task(
            _loop(memory.summarize_idle_conversations, SUMMARIZER_INTERVAL_SECONDS, "summarizer")
        ),
        asyncio.create_task(_loop(retention.sweep, RETENTION_INTERVAL_SECONDS, "retention")),
    ]


async def _loop(fn: Any, interval: float, name: str) -> None:
    while True:
        try:
            await asyncio.sleep(interval)
            await fn()
        except asyncio.CancelledError:
            return
        except Exception:
            log.exception("background_loop_error", loop=name)


async def shutdown_services(app: FastAPI) -> None:
    for task in getattr(app.state, "background_tasks", []):
        task.cancel()
    checkpoints = getattr(app.state, "checkpoints", None)
    if checkpoints is not None:
        await checkpoints.stop()
    adapter = getattr(app.state, "adapter", None)
    if adapter is not None:
        await adapter.close()
