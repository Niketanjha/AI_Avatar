"""LLM boundary types. Everything outside app/llm programs against these —
never against Anthropic SDK types (architecture.md §13.1)."""

from dataclasses import dataclass, field

# Stop reason a model returns when its own safety classifiers decline a request
# (HTTP 200). Current-generation models can return it; Haiku 4.5 does not.
REFUSAL_STOP_REASON = "refusal"


@dataclass
class TokenUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    def add(self, other: "TokenUsage") -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.cache_read_tokens += other.cache_read_tokens
        self.cache_write_tokens += other.cache_write_tokens


@dataclass(frozen=True)
class StreamEnd:
    stop_reason: str
    usage: TokenUsage


@dataclass(frozen=True)
class ChatMessage:
    role: str  # "user" | "assistant"
    content: str


@dataclass(frozen=True)
class ChatRequest:
    model: str
    system: str
    messages: list[ChatMessage]
    max_tokens: int
    effort: str | None = None  # None → thinking disabled (fast conversational path)
    cache_system: bool = True


@dataclass(frozen=True)
class JsonRequest:
    """Small non-streaming structured-output call (router / guardrail verdicts)."""

    model: str
    system: str
    user_content: str
    schema: dict[str, object]
    max_tokens: int = 512


@dataclass
class JsonResult:
    data: dict[str, object] = field(default_factory=dict)
    usage: TokenUsage = field(default_factory=TokenUsage)
