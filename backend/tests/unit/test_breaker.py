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


def test_abandoned_probe_frees_the_half_open_slot(monkeypatch: pytest.MonkeyPatch) -> None:
    times = iter([0.0] + [100.0] * 8)
    monkeypatch.setattr("app.llm.breaker.time.monotonic", lambda: next(times))
    breaker = CircuitBreaker(failure_threshold=1, cooldown_seconds=30)
    breaker.record_failure()  # opens at t=0
    breaker.before_call()  # t=100 → the single half-open probe
    # The probing call is dropped with no outcome (client hung up, or an early
    # model start was discarded). Without a hand-back every later call would
    # be refused as "probe in flight" for good.
    breaker.record_abandoned()
    breaker.before_call()  # a new probe is allowed
    breaker.record_success()
    assert breaker.state == "closed"
