"""Input size/encoding limits — first gate, <1 ms."""

from app.core.errors import MessageTooLarge, ValidationRejected


def enforce_limits(message: str, max_bytes: int) -> None:
    if not message or not message.strip():
        raise ValidationRejected("empty message")
    if len(message.encode("utf-8")) > max_bytes:
        raise MessageTooLarge(f"message exceeds {max_bytes} bytes")
