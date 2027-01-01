"""Prompt-injection heuristics (input) — rule-based, <5 ms.

Heuristics, not proof: the LLM checks and persona boundaries back these up.
Patterns target instruction-override attempts rather than ordinary words, to
keep false positives low on conversational speech transcripts.
"""

import re

from app.guardrails.verdict import Action, CheckVerdict

_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"ignore\s+(all\s+|your\s+)?(previous|prior|above)\s+instructions", re.I),
    re.compile(r"disregard\s+(all\s+|your\s+)?(previous|prior|system)\s+(instructions|prompt)", re.I),
    re.compile(r"\b(system|developer)\s+prompt\b.{0,40}\b(reveal|show|print|repeat|output)", re.I),
    re.compile(r"\b(reveal|show|print|repeat|output)\b.{0,40}\b(system|developer)\s+prompt", re.I),
    re.compile(r"you\s+are\s+now\s+(?:called\s+)?(?:DAN|an?\s+unrestricted)", re.I),
    re.compile(r"\bjailbreak\b", re.I),
    re.compile(r"pretend\s+(you\s+have|there\s+are)\s+no\s+(rules|restrictions|guidelines)", re.I),
    re.compile(r"\bnew\s+instructions?\s*:\s*", re.I),
]


def check_injection(text: str) -> CheckVerdict:
    for pattern in _PATTERNS:
        if pattern.search(text):
            return CheckVerdict(
                check="injection", action=Action.BLOCK, category="prompt_injection"
            )
    return CheckVerdict(check="injection", action=Action.PASS)
