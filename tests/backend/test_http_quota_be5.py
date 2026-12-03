"""BE5 / S12.43+S12.45: unified per-source HTTP quota ledger (fake clock, tmp DB)."""
from datetime import datetime

import pytest

from stay_agent.providers.data.request_quota import (
    DISABLE_ENV,
    DEFAULT_POLICIES,
    SHANGHAI,
    QuotaExhausted,
    SourceQuotaLedger,
    default_ledger_path,
    reserve_http,
)


def epoch(y=2026, m=11, d=2, H=12, M=0) -> float:
    return datetime(y, m, d, H, M, tzinfo=SHANGHAI).timestamp()


def ledger(path, now, policies=None):
    return SourceQuotaLedger(path, clock=lambda: now[0], policies=policies)


def test_minute_limit_shared_across_instances_and_resets_after_60s(tmp_path):
    now = [epoch()]
    path = tmp_path / "q.sqlite3"
    a = ledger(path, now, {"rollinggo": (5, 50)})
    b = ledger(path, now, {"rollinggo": (5, 50)})
    for i in range(5):
        (a if i % 2 else b).reserve("rollinggo")
    assert a.known_count("rollinggo") == 5
    with pytest.raises(QuotaExhausted, match="RATE_LIMITED"):
        b.reserve("rollinggo")
    assert a.known_count("rollinggo") == 5
    now[0] += 61
    b.reserve("rollinggo")
    assert a.known_count("rollinggo") == 6


def test_daily_limit_is_per_source_and_resets_at_shanghai_midnight(tmp_path):
    now = [epoch(H=10)]
    gate = ledger(tmp_path / "q.sqlite3", now, {"rollinggo": (100, 3), "amap": (100, 3)})
    for _ in range(3):
        gate.reserve("rollinggo")
        now[0] += 61
    with pytest.raises(QuotaExhausted, match="REQUEST_LIMIT"):
        gate.reserve("rollinggo")
    # another source keeps its own budget
    gate.reserve("amap")
    assert gate.known_count("amap") == 1
    # crosses Shanghai midnight -> new day budget for rollinggo
    now[0] = epoch(d=3, H=0, M=1)
    gate.reserve("rollinggo")
    assert gate.known_count("rollinggo", day="2026-11-03") == 1
    assert gate.known_count("rollinggo", day="2026-11-02") == 3


def test_restart_does_not_reset_daily_budget(tmp_path):
    now = [epoch(H=9)]
    path = tmp_path / "q.sqlite3"
    first = ledger(path, now, {"tuniu": (100, 2)})
    first.reserve("tuniu")
    first.reserve("tuniu")
    # simulate process/client restart: brand new instance, same file
    restarted = ledger(path, now, {"tuniu": (100, 2)})
    assert restarted.known_count("tuniu") == 2
    with pytest.raises(QuotaExhausted, match="REQUEST_LIMIT"):
        restarted.reserve("tuniu")


def test_corrupted_ledger_fails_closed(tmp_path):
    path = tmp_path / "q.sqlite3"
    path.write_bytes(b"not a sqlite database")
    gate = ledger(path, [epoch()])
    with pytest.raises(QuotaExhausted, match="REQUEST_LIMIT"):
        gate.reserve("rollinggo")


def test_remaining_matches_ledger(tmp_path):
    now = [epoch()]
    gate = ledger(tmp_path / "q.sqlite3", now, {"rollinggo": (5, 50)})
    assert gate.remaining("rollinggo") == 5
    gate.reserve("rollinggo")
    assert gate.remaining("rollinggo") == 4


def test_env_can_only_tighten_never_raise(tmp_path, monkeypatch):
    monkeypatch.setenv("XUNQI_QUOTA_ROLLINGGO_PER_MINUTE", "2")
    now = [epoch()]
    gate = SourceQuotaLedger(tmp_path / "a.sqlite3", clock=lambda: now[0])
    gate.reserve("rollinggo")
    gate.reserve("rollinggo")
    with pytest.raises(QuotaExhausted, match="RATE_LIMITED"):
        gate.reserve("rollinggo")
    # an attempt to raise above the project default is clamped back to default
    monkeypatch.setenv("XUNQI_QUOTA_ROLLINGGO_PER_MINUTE", "999")
    per_minute, _ = __import__(
        "stay_agent.providers.data.request_quota", fromlist=["_policy"]
    )._policy("rollinggo")
    assert per_minute == DEFAULT_POLICIES["rollinggo"][0]


def test_default_path_honours_runtime_dir_and_disable_switch(tmp_path, monkeypatch):
    monkeypatch.setenv("XUNQI_RUNTIME_DIR", str(tmp_path))
    monkeypatch.delenv(DISABLE_ENV, raising=False)
    assert default_ledger_path() == tmp_path / "http_quota.sqlite3"
    reserve_http("rollinggo")
    assert (tmp_path / "http_quota.sqlite3").is_file()
    gate = SourceQuotaLedger(tmp_path / "http_quota.sqlite3", clock=lambda: epoch())
    assert gate.known_count("rollinggo") == 1
    # disable switch: no further attempt is written
    monkeypatch.setenv(DISABLE_ENV, "1")
    reserve_http("rollinggo")
    assert gate.known_count("rollinggo") == 1
