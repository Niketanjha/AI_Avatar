"""Persona registry: runtime config from Postgres + immutable prompt files
from prompts/ (hybrid design, architecture.md §5 note + ai-workflow-rules).

Loaded once at startup into memory; a persona with a missing prompt file fails
startup loudly rather than failing a user turn later.
"""

from pathlib import Path

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.db.models import Persona

log = get_logger(__name__)

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "prompts"


class PersonaConfig(BaseModel):
    id: str
    display_name: str
    routing_description: str
    model_id: str
    max_tokens: int
    effort: str | None
    prompt_version: str
    guardrail_profile: str
    memory_policy: str
    enabled: bool
    system_prompt: str


class PersonaRegistry:
    def __init__(self, prompts_dir: Path = PROMPTS_DIR) -> None:
        self._prompts_dir = prompts_dir
        self._personas: dict[str, PersonaConfig] = {}
        self._system_prompts: dict[str, str] = {}
        self.loaded = False

    async def load(
        self, session: AsyncSession, model_overrides: dict[str, str] | None = None
    ) -> None:
        """`model_overrides` (persona id → model id, from settings) replaces a
        persona's reply model without touching its row — for trying a model;
        the permanent choice belongs in personas.model_id."""
        overrides = model_overrides or {}
        result = await session.execute(select(Persona))
        personas: dict[str, PersonaConfig] = {}
        for row in result.scalars():
            prompt_path = self._prompts_dir / row.id / f"{row.prompt_version}.md"
            if not prompt_path.is_file():
                raise FileNotFoundError(
                    f"persona '{row.id}' references missing prompt {prompt_path}"
                )
            personas[row.id] = PersonaConfig(
                id=row.id,
                display_name=row.display_name,
                routing_description=row.routing_description,
                model_id=overrides.get(row.id, row.model_id),
                max_tokens=row.max_tokens,
                effort=row.effort,
                prompt_version=row.prompt_version,
                guardrail_profile=row.guardrail_profile,
                memory_policy=row.memory_policy,
                enabled=row.enabled,
                system_prompt=prompt_path.read_text(encoding="utf-8"),
            )
        self._personas = personas
        self.loaded = True
        log.info("registry_loaded", personas=sorted(personas), enabled=sorted(self.enabled_ids()))
        applied = {pid: model for pid, model in overrides.items() if pid in personas}
        if applied:
            log.warning("persona_model_overrides_active", overrides=applied)

    def get(self, persona_id: str) -> PersonaConfig | None:
        persona = self._personas.get(persona_id)
        if persona is None or not persona.enabled:
            return None
        return persona

    def enabled(self) -> list[PersonaConfig]:
        return [p for p in self._personas.values() if p.enabled]

    def enabled_ids(self) -> list[str]:
        return [p.id for p in self.enabled()]

    def system_prompt(self, name: str, version: str = "v1") -> str:
        """Versioned utility prompts (router/crisis/safety/summarize) from
        prompts/_system/<name>_<version>.md."""
        key = f"{name}_{version}"
        if key not in self._system_prompts:
            path = self._prompts_dir / "_system" / f"{key}.md"
            self._system_prompts[key] = path.read_text(encoding="utf-8")
        return self._system_prompts[key]
