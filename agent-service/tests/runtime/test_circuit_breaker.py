from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from app.runtime.circuit_breaker import CircuitBreaker
from app.runtime.errors import CircuitOpen, UpstreamFailed


def fail():
    raise UpstreamFailed('unavailable')


def test_cooldown_limits_probes_and_recovers():
    now = [0.0]
    breaker = CircuitBreaker(failure_threshold=1, recovery_timeout_seconds=3, clock=lambda: now[0])
    with pytest.raises(UpstreamFailed):
        breaker.call(fail)
    with pytest.raises(CircuitOpen) as error:
        breaker.call(lambda: None)
    assert error.value.retry_after == 3
    now[0] = 3
    entered, release = Event(), Event()

    def probe():
        entered.set()
        assert release.wait(2)

    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(breaker.call, probe)
        try:
            assert entered.wait(2)
            assert breaker.snapshot()['state'] == 'HALF_OPEN'
            with pytest.raises(CircuitOpen):
                breaker.call(lambda: None)
        finally:
            release.set()
        future.result()
    assert breaker.snapshot()['state'] == 'CLOSED'


def test_neutral_error_preserves_failure_streak_and_probe_failure_reopens():
    now = [0.0]
    breaker = CircuitBreaker(failure_threshold=2, recovery_timeout_seconds=2, clock=lambda: now[0])
    with pytest.raises(UpstreamFailed):
        breaker.call(fail)
    with pytest.raises(ValueError):
        breaker.call(lambda: int('invalid'))
    assert breaker.snapshot()['consecutiveFailures'] == 1
    breaker.call(lambda: 'ok')
    assert breaker.snapshot()['consecutiveFailures'] == 0
    for _ in range(2):
        with pytest.raises(UpstreamFailed):
            breaker.call(fail)
    now[0] = 2
    with pytest.raises(UpstreamFailed):
        breaker.call(fail)
    assert breaker.snapshot()['tripsTotal'] == 2
    with pytest.raises(CircuitOpen) as error:
        breaker.call(lambda: None)
    assert error.value.retry_after == 2


def test_java_transport_excludes_4xx_and_trips_on_timeout_and_5xx(monkeypatch):
    from io import BytesIO
    from urllib.error import HTTPError

    from app.integration.business_client import (
        BusinessAccessError, BusinessAuthError, BusinessNetworkError, BusinessServerError,
        JavaBusinessClient,
    )

    client = JavaBusinessClient()
    outcomes = iter([401, 403, 500, None, 500, 500, 500])
    calls = []

    def open_request(request, timeout):
        status = next(outcomes)
        calls.append(status)
        if status is None:
            raise TimeoutError('timeout')
        raise HTTPError(request.full_url, status, 'test', {}, BytesIO(b''))

    monkeypatch.setattr(client._opener, 'open', open_request)
    for kind in (BusinessAuthError, BusinessAccessError, BusinessServerError,
                 BusinessNetworkError, BusinessServerError, BusinessServerError, BusinessServerError):
        with pytest.raises(kind):
            client.identity('test')
    with pytest.raises(CircuitOpen):
        client.identity('test')
    assert len(calls) == 7
    assert client.circuit_breaker.snapshot() == {
        'state': 'OPEN', 'consecutiveFailures': 5, 'failuresTotal': 5, 'tripsTotal': 1,
    }
