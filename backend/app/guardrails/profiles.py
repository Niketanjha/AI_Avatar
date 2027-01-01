"""Guardrail profiles (architecture.md §6). A profile selects which checks run
and whether output moderation blocks the stream."""

from dataclasses import dataclass


@dataclass(frozen=True)
class GuardrailProfile:
    name: str
    # Input
    llm_input_checks: bool = True  # crisis/abuse classification (always on in practice)
    # Output
    sentence_rule_checks: bool = True
    llm_output_mode: str = "async"  # "async" post-hoc | "sync" per-chunk blocking | "off"
    sync_chunk_sentences: int = 3  # chunk size for sync mode
    # Size of the FIRST sync chunk only. Smaller = the first words are spoken
    # sooner, at the price of one more safety call on replies longer than it.
    sync_first_chunk_sentences: int = 3


PROFILES: dict[str, GuardrailProfile] = {
    "standard": GuardrailProfile(name="standard", llm_output_mode="async"),
    "strict": GuardrailProfile(name="strict", llm_output_mode="sync"),
}


def get_profile(name: str) -> GuardrailProfile:
    return PROFILES.get(name, PROFILES["standard"])
