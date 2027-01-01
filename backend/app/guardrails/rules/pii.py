"""Rule-based PII detection/redaction. Shares patterns with the logging
redaction filter so the two can never drift apart."""

from app.core.logging import PII_PATTERNS
from app.guardrails.verdict import Action, CheckVerdict


def scan_and_redact(text: str) -> tuple[str, CheckVerdict]:
    found: list[str] = []
    redacted = text
    for label, pattern in PII_PATTERNS:
        if pattern.search(redacted):
            found.append(label)
            redacted = pattern.sub(f"[{label}-redacted]", redacted)
    if found:
        return redacted, CheckVerdict(
            check="pii", action=Action.REDACT, category=",".join(found)
        )
    return text, CheckVerdict(check="pii", action=Action.PASS)


def contains_pii(text: str) -> bool:
    return any(pattern.search(text) for _, pattern in PII_PATTERNS)
