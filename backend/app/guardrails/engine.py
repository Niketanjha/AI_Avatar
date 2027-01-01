"""Guardrails engine — stage orchestration over rule + LLM checks.

Placement (architecture.md §6): input rules run synchronously; the input LLM
classification runs as a parallel graph branch; sentence rule checks run
inline in the persona node before each `sentence` event; the output LLM check
runs async post-hoc (standard) or synchronously per chunk (strict).
"""

from app.guardrails import llm_checks
from app.guardrails.profiles import GuardrailProfile
from app.guardrails.rules.boundaries import check_sentence_boundaries
from app.guardrails.rules.injection import check_injection
from app.guardrails.rules.pii import scan_and_redact
from app.guardrails.verdict import Action, CheckVerdict, StageVerdicts
from app.llm.anthropic_adapter import AnthropicAdapter
from app.llm.types import TokenUsage


class GuardrailEngine:
    def __init__(
        self,
        adapter: AnthropicAdapter,
        utility_model: str,
        crisis_prompt: str,
        safety_prompt: str,
        refusal_fallback_model: str | None = None,
    ) -> None:
        self._adapter = adapter
        self._utility_model = utility_model
        self._crisis_prompt = crisis_prompt
        self._safety_prompt = safety_prompt
        self._refusal_fallback_model = refusal_fallback_model

    # --- Input stage -------------------------------------------------------

    def input_rules(self, message: str) -> tuple[str, StageVerdicts]:
        """Synchronous rule checks; returns (possibly redacted) message."""
        verdicts = StageVerdicts()
        redacted, pii_verdict = scan_and_redact(message)
        verdicts.verdicts.append(pii_verdict)
        verdicts.verdicts.append(check_injection(message))
        return redacted, verdicts

    async def input_llm(self, message: str) -> tuple[CheckVerdict, TokenUsage]:
        """Crisis/abuse classification — runs for every persona, every turn."""
        return await llm_checks.classify_input(
            self._adapter,
            self._utility_model,
            self._crisis_prompt,
            message,
            self._refusal_fallback_model,
        )

    # --- Output stage ------------------------------------------------------

    def check_sentence(self, sentence: str, profile: GuardrailProfile) -> CheckVerdict:
        """Inline per-sentence rule checks (<5 ms) before a sentence is emitted."""
        _, pii_verdict = scan_and_redact(sentence)
        if pii_verdict.action == Action.REDACT:
            return CheckVerdict(check="pii_leak", action=Action.SUPPRESS, category="pii")
        return check_sentence_boundaries(sentence, profile.name)

    async def output_llm(self, text: str) -> tuple[CheckVerdict, TokenUsage]:
        """Full/chunk safety review on the utility tier."""
        return await llm_checks.safety_check_output(
            self._adapter,
            self._utility_model,
            self._safety_prompt,
            text,
            self._refusal_fallback_model,
        )
