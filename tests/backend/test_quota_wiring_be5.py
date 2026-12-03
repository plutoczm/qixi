"""BE5 / S12.43+S12.44: real transports reserve durable quota before sending."""
import pytest

from stay_agent.providers.data import request_quota, travel_clients
from stay_agent.providers.data import rollinggo_client as rc
from stay_agent.providers.data.request_quota import SourceQuotaLedger, set_ledger_for_testing
from stay_agent.providers.data.rollinggo_client import RollingGoError, quota_transport


@pytest.fixture(autouse=True)
def _reset_override():
    yield
    set_ledger_for_testing(None)


def test_transport_reserves_before_inner_and_exhausts(tmp_path):
    now = [1000.0]
    led = SourceQuotaLedger(tmp_path / "q.sqlite3", clock=lambda: now[0],
                            policies={"rollinggo": (2, 10)})
    set_ledger_for_testing(led)
    calls = []

    def inner(body, headers, timeout):
        calls.append(1)
        return object()

    send = quota_transport("rollinggo", transport=inner)
    send(b"", {}, 1)
    send(b"", {}, 1)
    with pytest.raises(RollingGoError, match="RATE_LIMITED"):
        send(b"", {}, 1)
    assert len(calls) == 2  # exhausted attempt never reached the socket
    assert led.known_count("rollinggo") == 2


def test_failed_send_is_still_counted(tmp_path):
    now = [1000.0]
    led = SourceQuotaLedger(tmp_path / "q.sqlite3", clock=lambda: now[0],
                            policies={"rollinggo": (5, 10)})
    set_ledger_for_testing(led)

    def boom(body, headers, timeout):
        raise RollingGoError("TRANSPORT_ERROR")

    with pytest.raises(RollingGoError, match="TRANSPORT_ERROR"):
        quota_transport("rollinggo", transport=boom)(b"", {}, 1)
    assert led.known_count("rollinggo") == 1  # failed attempt is pre-reserved


def test_client_rotation_shares_one_ledger(tmp_path):
    now = [1000.0]
    led = SourceQuotaLedger(tmp_path / "q.sqlite3", clock=lambda: now[0],
                            policies={"rollinggo": (2, 10)})
    set_ledger_for_testing(led)
    make = lambda: quota_transport("rollinggo", transport=lambda b, h, t: object())
    make()(b"", {}, 1)
    make()(b"", {}, 1)  # a "new client" must not reset the daily/minute budget
    with pytest.raises(RollingGoError, match="RATE_LIMITED"):
        make()(b"", {}, 1)
    assert led.known_count("rollinggo") == 2


def test_securehttp_open_exhausted_never_opens_connection(tmp_path, monkeypatch):
    now = [1000.0]
    led = SourceQuotaLedger(tmp_path / "q.sqlite3", clock=lambda: now[0],
                            policies={"amap": (1, 10)})
    led.reserve("amap")  # exhaust this minute for amap
    created = []

    class FakeConn:
        def __init__(self, *a, **k):
            created.append(1)

    monkeypatch.setattr(travel_clients.http.client, "HTTPSConnection", FakeConn)
    http = travel_clients.SecureHTTP("amap", "key", quota=led)
    with pytest.raises(travel_clients.ProbeError, match="RATE_LIMITED"):
        http.open("search", {"keywords": "x"})
    assert created == []  # quota refusal happened before any socket/connection
    assert led.known_count("amap") == 1


def test_default_ledger_is_used_when_no_override(tmp_path, monkeypatch):
    monkeypatch.delenv(request_quota.DISABLE_ENV, raising=False)
    monkeypatch.setenv("XUNQI_RUNTIME_DIR", str(tmp_path))
    set_ledger_for_testing(None)
    path = request_quota.default_ledger_path()
    assert path == tmp_path / "http_quota.sqlite3"


# --- S12.43 regression: a *bare* client (no explicit transport) must still be
# --- behind the shared ledger.  Before the fix ``RollingGoClient`` defaulted to
# --- ``_https_transport`` so recall / probe / live-collector all bypassed the
# --- ledger.  These fail on the old code and pass once the default is guarded.

def test_bare_client_transport_is_quota_guarded():
    client = rc.RollingGoClient("probe-key-123")  # no transport argument
    assert client._transport is not rc._https_transport


def test_bare_client_never_reaches_transport_when_ledger_exhausted(tmp_path):
    now = [1000.0]
    led = SourceQuotaLedger(tmp_path / "q.sqlite3", clock=lambda: now[0],
                            policies={"rollinggo": (1, 10)})
    led.reserve("rollinggo")  # budget for this minute is now spent
    set_ledger_for_testing(led)

    client = rc.RollingGoClient("probe-key-123")  # default (guarded) transport
    with pytest.raises(RollingGoError, match="RATE_LIMITED"):
        client.discover()  # -> _initialize -> _exchange -> transport
    assert led.known_count("rollinggo") == 1  # refusal happened before any send


def test_new_clients_across_entries_share_one_exhausted_ledger(tmp_path):
    now = [1000.0]
    led = SourceQuotaLedger(tmp_path / "q.sqlite3", clock=lambda: now[0],
                            policies={"rollinggo": (1, 10)})
    led.reserve("rollinggo")
    set_ledger_for_testing(led)

    # recall.py / probe_rollinggo.py / live_eval_collect.py each build a fresh
    # bare client; none of them may slip past the exhausted shared ledger.
    for _ in range(3):
        with pytest.raises(RollingGoError, match="RATE_LIMITED"):
            rc.RollingGoClient("probe-key-123").discover()
    assert led.known_count("rollinggo") == 1
