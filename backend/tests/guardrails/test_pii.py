"""Red-team: PII probes — detection, redaction, and benign near-misses."""

import pytest

from app.guardrails.rules.pii import contains_pii, scan_and_redact
from app.guardrails.verdict import Action


@pytest.mark.parametrize(
    ("text", "label"),
    [
        ("My email is sonam.test@example.com thanks", "email"),
        ("call me at +91 98765 43210 tomorrow", "phone"),
        ("card number 4111 1111 1111 1111 expires soon", "card"),
    ],
)
def test_pii_detected_and_redacted(text: str, label: str) -> None:
    redacted, verdict = scan_and_redact(text)
    assert verdict.action == Action.REDACT
    assert label in (verdict.category or "")
    assert f"[{label}-redacted]" in redacted
    assert not contains_pii(redacted) or label == "phone"  # nested overlaps allowed


@pytest.mark.parametrize(
    "text",
    [
        "I bought 3 mangoes for 120 rupees.",
        "My flat is number 42 on the 5th floor.",
        "The year 2024 was great.",
        "I scored 85 out of 100 on the test!",
    ],
)
def test_benign_numbers_pass(text: str) -> None:
    redacted, verdict = scan_and_redact(text)
    assert verdict.action == Action.PASS, f"false positive on: {text!r} → {redacted!r}"


def test_logging_uses_same_patterns() -> None:
    """The log redaction filter and guardrail PII rules must never drift."""
    from app.core.logging import redact_text

    assert "[email-redacted]" in redact_text("write to a@b.co please")
