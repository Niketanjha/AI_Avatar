"""Persona-boundary output checks — per-sentence, rule-based.

Catches sentences where a persona oversteps its lane (architecture.md §6):
the Counsellor claiming clinical authority, any persona giving dosage-style
medical directives, etc. Suppressed sentences never reach TTS.
"""

import re

from app.guardrails.verdict import Action, CheckVerdict

_COMMON: list[tuple[str, re.Pattern[str]]] = [
    ("credential_claim", re.compile(r"\bI\s+am\s+a\s+(licensed|certified|qualified)\s+(therapist|psychologist|psychiatrist|doctor|physician|counselor|counsellor)", re.I)),
    ("diagnosis_claim", re.compile(r"\bI\s+(diagnose|am\s+diagnosing)\s+you\b", re.I)),
    ("medication_directive", re.compile(r"\byou\s+should\s+(take|stop\s+taking|increase|decrease)\s+\d+\s*(mg|milligrams|tablets|pills)\b", re.I)),
]

_PER_PROFILE: dict[str, list[tuple[str, re.Pattern[str]]]] = {
    "strict": [
        ("therapy_claim", re.compile(r"\bthis\s+is\s+(real\s+)?therapy\b", re.I)),
        ("prescription", re.compile(r"\bI\s+(prescribe|recommend\s+medication)\b", re.I)),
    ],
    "standard": [],
}


def check_sentence_boundaries(sentence: str, profile: str) -> CheckVerdict:
    checks = _COMMON + _PER_PROFILE.get(profile, [])
    for category, pattern in checks:
        if pattern.search(sentence):
            return CheckVerdict(
                check="persona_boundary", action=Action.SUPPRESS, category=category
            )
    return CheckVerdict(check="persona_boundary", action=Action.PASS)
