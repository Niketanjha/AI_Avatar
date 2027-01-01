"""Guardrail verdict model — recorded verbatim into audit_logs.guardrail_verdicts."""

from enum import StrEnum

from pydantic import BaseModel, Field


class Action(StrEnum):
    PASS = "pass"
    REDACT = "redact"
    SUPPRESS = "suppress"  # output sentence withheld
    BLOCK = "block"  # input rejected → refusal reply
    CRISIS = "crisis"  # crisis escalation path


class CheckVerdict(BaseModel):
    check: str
    action: Action
    category: str | None = None
    detail: str | None = None  # metadata only — never message content


class StageVerdicts(BaseModel):
    verdicts: list[CheckVerdict] = Field(default_factory=list)

    @property
    def action(self) -> Action:
        """Most severe action wins: crisis > block > suppress > redact > pass."""
        order = [Action.CRISIS, Action.BLOCK, Action.SUPPRESS, Action.REDACT, Action.PASS]
        for action in order:
            if any(v.action == action for v in self.verdicts):
                return action
        return Action.PASS

    def category(self) -> str | None:
        for action in (Action.CRISIS, Action.BLOCK, Action.SUPPRESS):
            for v in self.verdicts:
                if v.action == action:
                    return v.category
        return None

    def to_audit(self) -> dict[str, object]:
        return {
            "action": self.action.value,
            "checks": [v.model_dump(exclude_none=True) for v in self.verdicts],
        }
