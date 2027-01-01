"""Turn orchestration (architecture.md §4): pre-checks → graph invocation →
SSE assembly → persistence → audit → idempotency record.

Pre-stream failures (limits, rate, budget, idempotency conflicts) raise typed
errors that surface as plain JSON; once the SSE stream is open, failures
become `error` events. The audit row is always written before the terminal
event closes the stream (§13.3).
"""

import asyncio
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from app.api.sse import sse
from app.audit.service import AuditService
from app.cache.idempotency import ClaimStatus, IdempotencyStore
from app.cache.ratelimit import RateLimiter
from app.core.errors import BrainError, NotFoundError, TurnInFlight, ValidationRejected
from app.core.logging import get_logger
from app.core.settings import Settings
from app.db.repositories.conversations import ConversationRepository
from app.db.repositories.messages import MessageRepository
from app.db.session import Database
from app.graph.router import DEFAULT_PERSONA
from app.graph.state import TurnRuntime
from app.guardrails.engine import GuardrailEngine
from app.guardrails.rules.limits import enforce_limits
from app.guardrails.verdict import Action
from app.llm.pricing import compute_cost_usd
from app.llm.types import TokenUsage
from app.schemas.chat import ChatRequestBody
from app.services.budget import BudgetService
from app.services.memory import MemoryService
from app.services.registry import PersonaRegistry

log = get_logger(__name__)


@dataclass
class TurnContext:
    request_id: uuid.UUID
    device_id: uuid.UUID
    turn_id: str
    conversation_id: uuid.UUID
    is_new_conversation: bool
    requested_persona_id: str | None
    redacted_message: str
    input_rule_verdicts: dict[str, Any]
    memory_context: str
    replay_payload: dict[str, Any] | None = None
    mood: str | None = None
    # Clock origin for every latency figure of the turn: the moment the
    # request reached prepare_turn (so the pre-stream checks are counted).
    started_monotonic: float = field(default_factory=time.monotonic)
    prepare_ms: int = 0


class ChatService:
    def __init__(
        self,
        *,
        db: Database,
        registry: PersonaRegistry,
        graph: Any,
        engine: GuardrailEngine,
        audit: AuditService,
        idempotency: IdempotencyStore,
        rate_limiter: RateLimiter,
        budget: BudgetService,
        memory: MemoryService,
        settings: Settings,
    ) -> None:
        self._db = db
        self._registry = registry
        self._graph = graph
        self._engine = engine
        self._audit = audit
        self._idempotency = idempotency
        self._rate_limiter = rate_limiter
        self._budget = budget
        self._memory = memory
        self._settings = settings
        self._background: set[asyncio.Task[None]] = set()

    # --- Pre-stream --------------------------------------------------------

    async def prepare_turn(
        self, device_id: uuid.UUID, body: ChatRequestBody, request_id: uuid.UUID
    ) -> TurnContext:
        started = time.monotonic()
        enforce_limits(body.message, self._settings.max_message_bytes)
        await self._rate_limiter.check_and_count(device_id)
        await self._budget.check(device_id)

        claim = await self._idempotency.claim(device_id, body.turn_id)
        if claim.status == ClaimStatus.IN_FLIGHT:
            raise TurnInFlight(f"turn {body.turn_id} already running")
        if claim.status == ClaimStatus.DONE:
            payload = claim.payload or {}
            return TurnContext(
                request_id=request_id,
                device_id=device_id,
                turn_id=body.turn_id,
                conversation_id=uuid.UUID(str(payload.get("conversation_id", uuid.uuid4()))),
                is_new_conversation=False,
                requested_persona_id=payload.get("persona_id"),
                redacted_message="",
                input_rule_verdicts={},
                memory_context="",
                replay_payload=payload,
                started_monotonic=started,
            )

        try:
            # Redact before anything is persisted; the raw form never lands
            # anywhere (guardrail node re-runs the same idempotent rules).
            redacted, rule_verdicts = self._engine.input_rules(body.message)

            async with self._db.session() as session:
                conversations = ConversationRepository(session)
                requested: str | None
                if body.conversation_id is not None:
                    conversation = await conversations.get_for_device(
                        body.conversation_id, device_id
                    )
                    if conversation is None:
                        raise NotFoundError("conversation not found for device")
                    # Conversations are per-persona: routing is sticky after turn 1.
                    requested = conversation.persona_id
                    is_new = False
                else:
                    initial_persona = (
                        body.persona_id
                        if body.persona_id and self._registry.get(body.persona_id)
                        else self._default_persona()
                    )
                    if body.persona_id and self._registry.get(body.persona_id) is None:
                        raise ValidationRejected(f"unknown persona {body.persona_id}")
                    conversation = await conversations.create(device_id, initial_persona)
                    requested = body.persona_id  # None → auto-route on first turn
                    is_new = True
                await MessageRepository(session).add(
                    conversation.id, body.turn_id, "user", redacted
                )
                conversation_id = conversation.id

            memory_context = await self._memory.load_context(device_id, requested)
            return TurnContext(
                request_id=request_id,
                device_id=device_id,
                turn_id=body.turn_id,
                conversation_id=conversation_id,
                is_new_conversation=is_new,
                requested_persona_id=requested,
                redacted_message=redacted,
                input_rule_verdicts=rule_verdicts.to_audit(),
                memory_context=memory_context,
                mood=body.client.mood if body.client else None,
                started_monotonic=started,
                prepare_ms=int((time.monotonic() - started) * 1000),
            )
        except BaseException:
            await self._idempotency.release(device_id, body.turn_id)
            raise

    def _default_persona(self) -> str:
        ids = self._registry.enabled_ids()
        if not ids:
            raise ValidationRejected("no personas enabled")
        return DEFAULT_PERSONA if DEFAULT_PERSONA in ids else ids[0]

    # --- Stream ------------------------------------------------------------

    async def stream_turn(self, ctx: TurnContext) -> AsyncIterator[str]:
        if ctx.replay_payload is not None:
            async for chunk in self._replay(ctx):
                yield chunk
            return

        sentences: list[str] = []
        verdict_events: list[dict[str, Any]] = []
        usage_total = TokenUsage()
        cost_usd = 0.0
        outcome = "ok"
        stop_reason = "end_turn"
        persona_id = ctx.requested_persona_id
        model_used: str | None = None
        meta_sent = False
        first_token_ms: int | None = None
        sentence_index = 0
        crisis_seen = False
        # Latency breakdown, all in ms since the request arrived.
        timings: dict[str, int] = {"prepare_ms": ctx.prepare_ms}
        # Live per-turn objects for the graph (never checkpointed).
        runtime = TurnRuntime(mood=ctx.mood)

        def elapsed_ms(at: float | None = None) -> int:
            moment = time.monotonic() if at is None else at
            return int((moment - ctx.started_monotonic) * 1000)

        def meta() -> str:
            nonlocal meta_sent
            meta_sent = True
            return sse(
                "meta",
                {
                    "conversation_id": ctx.conversation_id,
                    "persona_id": persona_id,
                    "request_id": ctx.request_id,
                },
            )

        graph_input = {
            "messages": [{"role": "user", "content": ctx.redacted_message}],
            "device_id": str(ctx.device_id),
            "requested_persona_id": ctx.requested_persona_id,
            "memory_context": ctx.memory_context,
        }
        config = {"configurable": {"thread_id": str(ctx.conversation_id)}}

        try:
            async for event in self._graph.astream(
                graph_input, config=config, context=runtime, stream_mode="custom"
            ):
                etype = event.get("type")
                if etype == "stage":
                    # First occurrence wins: a fallback model restarting the
                    # reply must not overwrite when the first attempt began.
                    timings.setdefault(f"{event['name']}_ms", elapsed_ms(float(event["at"])))
                elif etype == "routing":
                    persona_id = str(event["persona_id"])
                    if not meta_sent:
                        yield meta()
                elif etype == "delta":
                    if first_token_ms is None:
                        first_token_ms = elapsed_ms()
                    if not meta_sent:
                        yield meta()
                    yield sse("delta", {"text": event["text"]})
                elif etype == "sentence":
                    if first_token_ms is None:
                        first_token_ms = elapsed_ms()
                    # What the user actually waits for: the first sentence
                    # cleared to be spoken.
                    timings.setdefault("first_sentence_ms", elapsed_ms())
                    if not meta_sent:
                        yield meta()
                    sentences.append(str(event["text"]))
                    yield sse("sentence", {"index": sentence_index, "text": event["text"]})
                    sentence_index += 1
                elif etype == "guardrail":
                    verdict_events.append(
                        {k: event.get(k) for k in ("stage", "action", "category", "check")}
                    )
                    if event.get("action") == Action.CRISIS.value:
                        crisis_seen = True
                    if not meta_sent:
                        yield meta()
                    yield sse(
                        "guardrail",
                        {
                            "stage": event.get("stage"),
                            "action": event.get("action"),
                            "category": event.get("category"),
                        },
                    )
                elif etype == "usage":
                    event_model = str(event.get("model") or "")
                    model = (
                        self._settings.utility_model if event_model == "utility" else event_model
                    )
                    usage = TokenUsage(
                        input_tokens=int(event.get("input_tokens", 0)),
                        output_tokens=int(event.get("output_tokens", 0)),
                        cache_read_tokens=int(event.get("cache_read_tokens", 0)),
                        cache_write_tokens=int(event.get("cache_write_tokens", 0)),
                    )
                    usage_total.add(usage)
                    cost_usd += compute_cost_usd(model, usage, self._settings.model_prices)
                    if event.get("purpose") == "persona":
                        model_used = model
                elif etype == "final":
                    outcome = str(event.get("outcome", outcome))
                    stop_reason = str(event.get("stop_reason", stop_reason))
                    if event.get("model"):
                        model_used = str(event["model"])

            reply_text = " ".join(sentences)
            await self._finish_turn(
                ctx,
                persona_id=persona_id,
                reply_text=reply_text,
                outcome=outcome,
                crisis_seen=crisis_seen,
            )
            await self._budget.add_usage(
                ctx.device_id, usage_total.input_tokens + usage_total.output_tokens
            )
            await self._write_audit(
                ctx,
                persona_id=persona_id,
                model_used=model_used,
                usage=usage_total,
                cost_usd=cost_usd,
                verdicts=verdict_events,
                outcome=outcome,
                first_token_ms=first_token_ms,
                speculative=_speculative_state(runtime),
            )
            await self._record_idempotent(ctx, persona_id, sentences, outcome, usage_total, cost_usd)
            self._schedule_posthoc_check(ctx, persona_id, reply_text)

            timings["total_ms"] = elapsed_ms()
            log.info(
                "turn_timings",
                turn_id=ctx.turn_id,
                persona=persona_id,
                model=model_used,
                outcome=outcome,
                speculative=_speculative_state(runtime),
                **timings,
            )
            if not meta_sent:
                yield meta()
            yield sse(
                "done",
                {
                    "stop_reason": stop_reason,
                    "outcome": outcome,
                    "usage": {
                        "input_tokens": usage_total.input_tokens,
                        "output_tokens": usage_total.output_tokens,
                        "cache_read_tokens": usage_total.cache_read_tokens,
                    },
                    "cost_usd": round(cost_usd, 6),
                    "latency_ms": timings["total_ms"],
                    "timings": timings,
                },
            )
        except asyncio.CancelledError:
            # Client disconnected — abort cleanly, allow a retry of this turn.
            await self._write_audit(
                ctx,
                persona_id=persona_id,
                model_used=model_used,
                usage=usage_total,
                cost_usd=cost_usd,
                verdicts=verdict_events,
                outcome="cancelled",
                first_token_ms=first_token_ms,
                speculative=_speculative_state(runtime),
            )
            await self._idempotency.release(ctx.device_id, ctx.turn_id)
            raise
        except Exception as exc:
            log.exception("turn_failed", turn_id=ctx.turn_id)
            await self._write_audit(
                ctx,
                persona_id=persona_id,
                model_used=model_used,
                usage=usage_total,
                cost_usd=cost_usd,
                verdicts=verdict_events,
                outcome="error",
                first_token_ms=first_token_ms,
                speculative=_speculative_state(runtime),
            )
            await self._idempotency.release(ctx.device_id, ctx.turn_id)
            code, message, retryable = "internal_error", "Something went wrong.", True
            if isinstance(exc, BrainError):
                code, message, retryable = exc.code, exc.client_message, exc.retryable
            if not meta_sent:
                yield meta()
            yield sse("error", {"code": code, "message": message, "retryable": retryable})
        finally:
            # However the turn ended, an early-started model stream that nobody
            # read must not keep running (and billing) in the background.
            if runtime.speculative is not None:
                await runtime.speculative.cancel()

    # --- Helpers -----------------------------------------------------------

    async def _replay(self, ctx: TurnContext) -> AsyncIterator[str]:
        payload = ctx.replay_payload or {}
        yield sse(
            "meta",
            {
                "conversation_id": payload.get("conversation_id"),
                "persona_id": payload.get("persona_id"),
                "request_id": ctx.request_id,
                "replayed": True,
            },
        )
        for index, text in enumerate(payload.get("sentences", [])):
            yield sse("sentence", {"index": index, "text": text})
        yield sse(
            "done",
            {
                "stop_reason": payload.get("stop_reason", "end_turn"),
                "outcome": payload.get("outcome", "ok"),
                "usage": payload.get("usage", {}),
                "cost_usd": 0.0,
                "replayed": True,
            },
        )

    async def _finish_turn(
        self,
        ctx: TurnContext,
        *,
        persona_id: str | None,
        reply_text: str,
        outcome: str,
        crisis_seen: bool,
    ) -> None:
        async with self._db.session() as session:
            conversations = ConversationRepository(session)
            if reply_text:
                await MessageRepository(session).add(
                    ctx.conversation_id, ctx.turn_id, "assistant", reply_text
                )
            if (
                ctx.is_new_conversation
                and persona_id
                and self._registry.get(persona_id) is not None
            ):
                await conversations.set_persona(ctx.conversation_id, persona_id)
            await conversations.touch(ctx.conversation_id)
            if crisis_seen or outcome == "crisis":
                await conversations.flag(ctx.conversation_id)

    async def _write_audit(
        self,
        ctx: TurnContext,
        *,
        persona_id: str | None,
        model_used: str | None,
        usage: TokenUsage,
        cost_usd: float,
        verdicts: list[dict[str, Any]],
        outcome: str,
        first_token_ms: int | None,
        speculative: str | None = None,
    ) -> None:
        persona = self._registry.get(persona_id) if persona_id else None
        merged_verdicts: dict[str, Any] = dict(ctx.input_rule_verdicts)
        if verdicts:
            merged_verdicts["events"] = verdicts
        if speculative is not None:
            # "discarded" = a model call was started and thrown away unread:
            # its tokens are billed by Anthropic but absent from this row.
            merged_verdicts["speculative"] = speculative
        await self._audit.record(
            request_id=ctx.request_id,
            device_id=ctx.device_id,
            conversation_id=ctx.conversation_id,
            turn_id=ctx.turn_id,
            persona_id=persona_id,
            model_id=model_used,
            prompt_version=persona.prompt_version if persona else None,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_read_tokens=usage.cache_read_tokens,
            cache_write_tokens=usage.cache_write_tokens,
            cost_usd=round(cost_usd, 6),
            latency_first_token_ms=first_token_ms,
            latency_total_ms=int((time.monotonic() - ctx.started_monotonic) * 1000),
            guardrail_verdicts=merged_verdicts,
            cache_hit=usage.cache_read_tokens > 0,
            outcome=outcome,
        )

    async def _record_idempotent(
        self,
        ctx: TurnContext,
        persona_id: str | None,
        sentences: list[str],
        outcome: str,
        usage: TokenUsage,
        cost_usd: float,
    ) -> None:
        persona = self._registry.get(persona_id) if persona_id else None
        strict = persona is not None and persona.guardrail_profile == "strict"
        payload: dict[str, Any] = {
            "conversation_id": str(ctx.conversation_id),
            "persona_id": persona_id,
            "outcome": outcome,
            "usage": {
                "input_tokens": usage.input_tokens,
                "output_tokens": usage.output_tokens,
                "cache_read_tokens": usage.cache_read_tokens,
            },
        }
        if not strict:
            # Counsellor replies are never cached (architecture.md §13.6).
            payload["sentences"] = sentences
        await self._idempotency.record_done(ctx.device_id, ctx.turn_id, payload)

    def _schedule_posthoc_check(
        self, ctx: TurnContext, persona_id: str | None, reply_text: str
    ) -> None:
        """Async post-hoc LLM safety audit for the standard profile — flags,
        never blocks (strict profiles were gated synchronously in-stream)."""
        persona = self._registry.get(persona_id) if persona_id else None
        if not reply_text or persona is None or persona.guardrail_profile != "standard":
            return

        async def check() -> None:
            verdict, _usage = await self._engine.output_llm(reply_text)
            if verdict.action != Action.PASS:
                log.warning(
                    "posthoc_flagged", turn_id=ctx.turn_id, category=verdict.category
                )
                await self._audit.record(
                    request_id=ctx.request_id,
                    device_id=ctx.device_id,
                    conversation_id=ctx.conversation_id,
                    turn_id=ctx.turn_id,
                    persona_id=persona_id,
                    model_id=None,
                    prompt_version=persona.prompt_version if persona else None,
                    guardrail_verdicts={"posthoc": verdict.model_dump(exclude_none=True)},
                    outcome="posthoc_flagged",
                )

        task = asyncio.create_task(check())
        self._background.add(task)
        task.add_done_callback(self._background.discard)


def _speculative_state(runtime: TurnRuntime) -> str | None:
    """None: no early model start this turn. "used": the persona node read it.
    "discarded": started, then dropped unread (crisis/blocked/cancelled)."""
    if runtime.speculative is None:
        return None
    return "used" if runtime.speculative.consumed else "discarded"
