"""Delta stream → sentence segmentation.

Mirrors the mobile app's SentenceChunker contract: the app feeds TTS from
completed sentences, so boundaries here define what the avatar speaks and what
output guardrails inspect (architecture.md §6, §11).
"""

import re

# A sentence ends at . ! ? … or the Devanagari danda (। ॥ — Hindi's full stop)
# when followed by whitespace. Common abbreviations and decimals are protected
# by requiring the char before the terminator not to be part of a known short
# abbreviation. Without the danda a Hindi reply would be one "sentence" that
# only reaches TTS when the whole reply has finished.
_BOUNDARY = re.compile(r"([.!?…।॥]+)(\s+)")
_ABBREVIATIONS = {"mr", "mrs", "ms", "dr", "st", "vs", "e.g", "i.e", "etc"}


class SentenceBuffer:
    def __init__(self) -> None:
        self._buffer = ""

    def push(self, delta: str) -> list[str]:
        """Feed a delta; returns any sentences completed by it."""
        self._buffer += delta
        sentences: list[str] = []
        while True:
            match = _BOUNDARY.search(self._buffer)
            if match is None:
                break
            end = match.end(1)
            candidate = self._buffer[:end].strip()
            tail_word = candidate[: match.start(1)].rsplit(None, 1)[-1].lower() if candidate else ""
            if tail_word.rstrip(".") in _ABBREVIATIONS or len(candidate) < 2:
                # Not a real boundary — search after this terminator.
                next_match = _BOUNDARY.search(self._buffer, match.end())
                if next_match is None:
                    break
                match = next_match
                end = match.end(1)
                candidate = self._buffer[:end].strip()
            sentences.append(candidate)
            self._buffer = self._buffer[match.end() :]
        return sentences

    def flush(self) -> str | None:
        """Return any trailing text as a final sentence."""
        remainder = self._buffer.strip()
        self._buffer = ""
        return remainder or None
