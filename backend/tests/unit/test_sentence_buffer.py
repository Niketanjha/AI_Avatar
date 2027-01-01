from app.text.sentence_buffer import SentenceBuffer


def test_basic_sentence_split() -> None:
    buffer = SentenceBuffer()
    out = buffer.push("Hello there! How are")
    assert out == ["Hello there!"]
    out = buffer.push(" you today? Fine.")
    assert out == ["How are you today?"]
    assert buffer.flush() == "Fine."


def test_deltas_split_mid_sentence() -> None:
    buffer = SentenceBuffer()
    collected: list[str] = []
    for delta in ["This ", "is a sent", "ence. And ano", "ther one. Tail"]:
        collected.extend(buffer.push(delta))
    assert collected == ["This is a sentence.", "And another one."]
    assert buffer.flush() == "Tail"


def test_abbreviation_not_boundary() -> None:
    buffer = SentenceBuffer()
    out = buffer.push("I met Dr. Smith yesterday. He was kind.")
    assert out[0] == "I met Dr. Smith yesterday."


def test_flush_empty() -> None:
    buffer = SentenceBuffer()
    assert buffer.flush() is None


def test_question_and_ellipsis() -> None:
    # Ellipsis is a legitimate TTS pause point, so it closes a sentence.
    buffer = SentenceBuffer()
    out = buffer.push("Really? Well… maybe. ")
    assert out == ["Really?", "Well…", "maybe."]


def test_hindi_danda_closes_a_sentence() -> None:
    # Devanagari uses the danda, not a full stop — each one must release a
    # sentence to TTS instead of holding the whole reply to the end.
    buffer = SentenceBuffer()
    collected: list[str] = []
    for delta in ["नमस्ते। आप ", "कैसे हैं? मैं ठीक ", "हूँ। चलिए"]:
        collected.extend(buffer.push(delta))
    assert collected == ["नमस्ते।", "आप कैसे हैं?", "मैं ठीक हूँ।"]
    assert buffer.flush() == "चलिए"


def test_hinglish_mixed_terminators() -> None:
    buffer = SentenceBuffer()
    out = buffer.push("Arre wah! Yeh toh bahut accha hai. बहुत बढ़िया॥ ")
    assert out == ["Arre wah!", "Yeh toh bahut accha hai.", "बहुत बढ़िया॥"]
