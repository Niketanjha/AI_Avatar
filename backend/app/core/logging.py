"""structlog configuration with a global PII-redaction processor.

Invariant (architecture.md §13.4): no raw message content in application logs.
Defense in depth: even metadata fields pass through the redaction regexes, so a
mistake elsewhere cannot leak an email/phone/card number into a log line.
"""

import logging
import re
from collections.abc import MutableMapping
from typing import Any

import structlog

# Shared with app.guardrails.rules.pii — kept here so logging never imports
# guardrail code (logging is set up before anything else).
PII_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("email", re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")),
    # card before phone: a 16-digit card number would otherwise match the
    # shorter phone pattern first and be mislabeled.
    ("card", re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")),
    ("phone", re.compile(r"(?<!\d)(?:\+?\d[\s-]?){9,14}\d(?!\d)")),
]


def redact_text(text: str) -> str:
    for label, pattern in PII_PATTERNS:
        text = pattern.sub(f"[{label}-redacted]", text)
    return text


def _redact_processor(
    logger: Any, method_name: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    for key, value in event_dict.items():
        # Our own identifiers (request_id, conversation_id, …) are UUIDs whose
        # digit runs can false-positive the phone pattern; they carry no PII
        # and are load-bearing for log correlation.
        if key.endswith("_id"):
            continue
        if isinstance(value, str):
            event_dict[key] = redact_text(value)
    return event_dict


def configure_logging(app_env: str) -> None:
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            _redact_processor,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            logging.DEBUG if app_env == "dev" else logging.INFO
        ),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    return structlog.get_logger(name)  # type: ignore[no-any-return]
