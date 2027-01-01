"""Memory service (architecture.md §7): loads cross-session user memory for
injection into persona context, and summarizes idle conversations into new
memory rows / tutor progress via the utility tier.

Privacy rules enforced here: personas with memory_policy "minimal" (the
Counsellor) neither read persona-scoped memories beyond shared ones nor
produce any memories at all ([DECISION NEEDED] #4 resolved to the safe lean:
none at all at launch).
"""

import uuid

from app.core.errors import ModelRefused, UpstreamUnavailable
from app.core.logging import get_logger
from app.db.repositories.conversations import ConversationRepository
from app.db.repositories.memory import MemoryRepository
from app.db.repositories.messages import MessageRepository
from app.db.repositories.tutor import TutorProgressRepository
from app.db.session import Database
from app.llm.anthropic_adapter import AnthropicAdapter
from app.llm.types import JsonRequest
from app.services.registry import PersonaRegistry

log = get_logger(__name__)

_SUMMARY_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "facts": {"type": "array", "items": {"type": "string"}},
        "preferences": {"type": "array", "items": {"type": "string"}},
        "cefr_estimate": {
            "type": "string",
            "enum": ["A1", "A2", "B1", "B2", "C1", "C2", "unknown"],
        },
        "error_patterns": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["facts", "preferences", "cefr_estimate", "error_patterns"],
    "additionalProperties": False,
}

IDLE_MINUTES = 30
MAX_NOTES_PER_CONVERSATION = 6


def _str_list(data: dict[str, object], key: str) -> list[str]:
    raw = data.get(key)
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, str)]


class MemoryService:
    def __init__(
        self,
        db: Database,
        adapter: AnthropicAdapter,
        registry: PersonaRegistry,
        utility_model: str,
    ) -> None:
        self._db = db
        self._adapter = adapter
        self._registry = registry
        self._utility_model = utility_model

    async def load_context(self, device_id: uuid.UUID, persona_id: str | None) -> str:
        persona = self._registry.get(persona_id) if persona_id else None
        scope = None
        if persona is not None and persona.memory_policy != "minimal":
            scope = persona.id
        async with self._db.session() as session:
            rows = await MemoryRepository(session).load(device_id, scope)
            notes = [f"- {m.content}" for m in rows]
            if persona is not None and persona.id == "english_tutor":
                progress = await TutorProgressRepository(session).get(device_id)
                if progress is not None and progress.cefr_estimate:
                    patterns = ", ".join(sorted(progress.error_patterns)) or "none noted"
                    notes.append(
                        f"- Current English level estimate: {progress.cefr_estimate}."
                        f" Recurring error patterns: {patterns}."
                    )
        return "\n".join(notes)

    async def summarize_idle_conversations(self) -> int:
        """One sweep: summarize active conversations idle for >IDLE_MINUTES.
        Returns the number processed. Called by the background loop."""
        async with self._db.session() as session:
            idle = await ConversationRepository(session).list_idle_active(IDLE_MINUTES)
            work = [(c.id, c.device_id, c.persona_id) for c in idle]

        processed = 0
        for conversation_id, device_id, persona_id in work:
            try:
                await self._summarize_one(conversation_id, device_id, persona_id)
                processed += 1
            except Exception:
                log.exception("summarize_failed", conversation_id=str(conversation_id))
        return processed

    async def _summarize_one(
        self, conversation_id: uuid.UUID, device_id: uuid.UUID, persona_id: str
    ) -> None:
        persona = self._registry.get(persona_id)
        # Counsellor (minimal policy) conversations produce no memory at all —
        # mark them summarized without reading content into a model.
        if persona is None or persona.memory_policy == "minimal":
            async with self._db.session() as session:
                await ConversationRepository(session).set_status(conversation_id, "summarized")
            return

        async with self._db.session() as session:
            messages = await MessageRepository(session).recent(conversation_id)
        if len(messages) < 4:  # nothing worth extracting
            async with self._db.session() as session:
                await ConversationRepository(session).set_status(conversation_id, "summarized")
            return

        transcript = "\n".join(f"{m.role}: {m.content}" for m in messages)
        try:
            result = await self._adapter.complete_json(
                JsonRequest(
                    model=self._utility_model,
                    system=self._registry.system_prompt("summarize"),
                    user_content=f"Persona: {persona_id}\n\nTranscript:\n{transcript}",
                    schema=_SUMMARY_SCHEMA,
                    max_tokens=1024,
                )
            )
        except ModelRefused:
            # Asking again gets the same answer: close the conversation out
            # with no memory rather than re-sending it on every sweep.
            log.warning("summarizer_refused", conversation_id=str(conversation_id))
            async with self._db.session() as session:
                await ConversationRepository(session).set_status(conversation_id, "summarized")
            return
        except UpstreamUnavailable:
            log.warning("summarizer_unavailable", conversation_id=str(conversation_id))
            return  # stays active; retried next sweep

        data = result.data
        async with self._db.session() as session:
            memory = MemoryRepository(session)
            notes = 0
            for kind, key in (("fact", "facts"), ("preference", "preferences")):
                for content in _str_list(data, key)[:MAX_NOTES_PER_CONVERSATION]:
                    if content.strip():
                        await memory.add(device_id, kind, content.strip(), None, conversation_id)
                        notes += 1
            if persona_id == "english_tutor":
                cefr = str(data.get("cefr_estimate", "unknown"))
                patterns = {p: True for p in _str_list(data, "error_patterns")[:5]}
                if cefr != "unknown" or patterns:
                    await TutorProgressRepository(session).upsert(
                        device_id, None if cefr == "unknown" else cefr, patterns
                    )
            await ConversationRepository(session).set_status(conversation_id, "summarized")
        log.info(
            "conversation_summarized",
            conversation_id=str(conversation_id),
            notes=notes,
            persona=persona_id,
        )
