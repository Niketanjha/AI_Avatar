"""SSE wire formatting for the /v1/chat stream (architecture.md §11)."""

import json
from typing import Any


def sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"
