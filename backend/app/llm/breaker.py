"""Circuit breaker for the Anthropic API (architecture.md §10): open after N
consecutive failures → fail fast (callers degrade gracefully via the fallback
chain / canned replies) → half-open probe after a cooldown."""

import time

from app.core.errors import UpstreamUnavailable
from app.core.logging import get_logger

log = get_logger(__name__)


class CircuitBreaker:
    def __init__(self, failure_threshold: int = 5, cooldown_seconds: float = 30.0) -> None:
        self._threshold = failure_threshold
        self._cooldown = cooldown_seconds
        self._consecutive_failures = 0
        self._opened_at: float | None = None
        self._probing = False

    @property
    def state(self) -> str:
        if self._opened_at is None:
            return "closed"
        if time.monotonic() - self._opened_at >= self._cooldown:
            return "half_open"
        return "open"

    def before_call(self) -> None:
        state = self.state
        if state == "open":
            raise UpstreamUnavailable("circuit breaker open")
        if state == "half_open":
            if self._probing:
                raise UpstreamUnavailable("circuit breaker half-open, probe in flight")
            self._probing = True

    def record_success(self) -> None:
        if self._opened_at is not None:
            log.info("circuit_breaker_closed")
        self._consecutive_failures = 0
        self._opened_at = None
        self._probing = False

    def record_abandoned(self) -> None:
        """The call was dropped before it had an outcome (client disconnected,
        or a speculative start was discarded). Neither a success nor a
        failure — but a half-open probe slot must be handed back, or every
        later call would be rejected as "probe in flight" forever."""
        self._probing = False

    def record_failure(self) -> None:
        self._probing = False
        self._consecutive_failures += 1
        if self._consecutive_failures >= self._threshold and self._opened_at is None:
            self._opened_at = time.monotonic()
            log.warning("circuit_breaker_opened", failures=self._consecutive_failures)
        elif self._opened_at is not None:
            self._opened_at = time.monotonic()  # failed probe → restart cooldown
