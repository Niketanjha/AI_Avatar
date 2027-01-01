import pytest

from app.core.errors import UpstreamUnavailable
from app.llm.breaker import CircuitBreaker


def test_opens_after_threshold() -> None:
    breaker = CircuitBreaker(failure_threshold=3, cooldown_seconds=60)
    for _ in range(3):
        breaker.before_call()
        breaker.record_failure()
    assert breaker.state == "open"
    with pytest.raises(UpstreamUnavailable):
        breaker.before_call()


def test_success_resets() -> None:
    breaker = CircuitBreaker(failure_threshold=2)
    breaker.record_failure()
    breaker.record_success()
    breaker.record_failure()
    assert breaker.state == "closed"


def test_half_open_probe_and_close(monkeypatch: pytest.MonkeyPatch) -> None:
    times = iter([0.0, 0.0] + [100.0] * 8)
    monkeypatch.setattr("app.llm.breaker.time.monotonic", lambda: next(times))
    breaker = CircuitBreaker(failure_threshold=1, cooldown_seconds=30)
    breaker.record_failure()  # opens at t=0
    assert breaker.state == "open"  # t=0
    # t=100 → half-open, one probe allowed
    assert breaker.state == "half_open"
    breaker.before_call()
    with pytest.raises(UpstreamUnavailable):
        breaker.before_call()  # second concurrent probe rejected
    breaker.record_success()
    assert breaker.state == "closed"
