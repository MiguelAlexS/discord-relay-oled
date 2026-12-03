import pytest

from relay.gateway import Lifecycle, transition


@pytest.mark.parametrize("start,event,demand,end", [
    ("Idle", "demand_up", 1, "Connecting"),
    ("Connecting", "ready", 1, "Live"),
    ("Connecting", "connect_failed", 1, "Backoff"),
    ("Connecting", "demand_down", 0, "Connecting"),
    ("Connecting", "demand_up", 1, "Connecting"),
    ("Connecting", "connect_failed", 0, "Idle"),
    ("Backoff", "retry_due", 1, "Connecting"),
    ("Backoff", "demand_down", 0, "Idle"),
    ("Live", "demand_down", 0, "Grace"),
    ("Live", "gateway_lost", 1, "Connecting"),
    ("Grace", "demand_up", 1, "Live"),
    ("Grace", "grace_expired", 0, "Stopping"),
    ("Grace", "gateway_lost", 0, "Stopping"),
    ("Stopping", "demand_up", 1, "Stopping"),
    ("Stopping", "demand_down", 0, "Stopping"),
    ("Stopping", "closed", 0, "Idle"),
    ("Stopping", "closed", 1, "Connecting"),
])
def test_transition_table(start, event, demand, end):
    assert transition(start, event, demand) == end


def test_unexpected_event_reported(caplog):
    assert transition("Idle", "ready", 0) == "Idle"
    assert "ready" in caplog.text and "Idle" in caplog.text


def test_close_during_handshake():
    lifecycle = Lifecycle()
    lifecycle.open()
    lifecycle.close()
    lifecycle.event("ready")
    assert lifecycle.state == "Grace"


def test_reopen_during_shutdown():
    lifecycle = Lifecycle()
    lifecycle.open()
    lifecycle.event("ready")
    lifecycle.close()
    lifecycle.event("grace_expired")
    lifecycle.open()
    lifecycle.event("closed")
    assert lifecycle.state == "Connecting"


def test_cancel_retry():
    lifecycle = Lifecycle()
    lifecycle.open()
    lifecycle.event("connect_failed")
    lifecycle.close()
    lifecycle.event("retry_due")
    assert lifecycle.state == "Idle"


def test_backoff_cap_and_reset():
    lifecycle = Lifecycle()
    lifecycle.open()
    delays = []
    for _ in range(20):
        lifecycle.event("connect_failed")
        delays.append(lifecycle.retry_delay)
        lifecycle.event("retry_due")
    assert delays[:3] == [1, 2, 4]
    assert delays[-1] == delays[-2] == 60
    lifecycle.event("ready")
    lifecycle.event("gateway_lost")
    lifecycle.event("connect_failed")
    assert lifecycle.retry_delay == 1


def test_stale_grace_timeout():
    lifecycle = Lifecycle()
    lifecycle.open()
    lifecycle.event("ready")
    lifecycle.close()
    lifecycle.open()
    lifecycle.event("grace_expired")
    assert lifecycle.state == "Live"


def test_multiple_streams():
    lifecycle = Lifecycle()
    for _ in range(3):
        lifecycle.open()
    lifecycle.event("ready")
    assert lifecycle.streams == 3
    for _ in range(2):
        lifecycle.close()
        assert lifecycle.state == "Live"
    lifecycle.close()
    lifecycle.close()
    assert lifecycle.state == "Grace" and lifecycle.streams == 0
