"""Developer-mode S12.29: idempotent replay, node retry, compensation ledger.

Offline: NodeRunner only executes local pass-through callables; no suppliers,
models or database are touched.
"""
from fastapi.testclient import TestClient

from stay_agent.devmode import reliability as rel
from stay_agent.main import create_app
from stay_agent.storage import SessionStore


def _client(tmp_path, monkeypatch, *, mode="developer"):
    monkeypatch.delenv("XUNQI_OPEN_MODE", raising=False)
    if mode is not None:
        monkeypatch.setenv("XUNQI_OPEN_MODE", mode)
    app = create_app(
        session_store=SessionStore(tmp_path / "search.sqlite3"),
        web_root=tmp_path / "web",
    )
    return TestClient(app, base_url="http://127.0.0.1")


def test_retry_recovers_from_transient_failure():
    calls = {"n": 0}

    def flaky(state):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("boom")
        return {**state, "ok": True}

    runner = rel.NodeRunner({"retry": {"attempts": 2}})
    result = runner.run("run-1", [("a", flaky)])
    assert result.ok is True
    assert result.retries == 1
    assert result.steps == ["a"]
    assert calls["n"] == 2


def test_idempotent_replay_runs_steps_once():
    calls = {"n": 0}

    def step(state):
        calls["n"] += 1
        return {**state, "value": calls["n"]}

    runner = rel.NodeRunner()
    first = runner.run("op-key", [("x", step)])
    second = runner.run("op-key", [("x", step)])
    assert calls["n"] == 1
    assert first.replayed is False
    assert second.replayed is True
    assert second.state["value"] == 1


def test_terminal_failure_compensates_prior_steps():
    def ok(state):
        return {**state, "a": 1}

    def bad(state):
        raise ValueError("nope")

    runner = rel.NodeRunner({"retry": {"attempts": 1}})
    result = runner.run("run-fail", [("a", ok), ("b", bad)])
    assert result.ok is False
    assert result.error == "b:ValueError"
    assert result.compensations == ["a"]
    assert runner.ledger.entries == [
        {"node": "a", "error": "ValueError", "action": "compensate"}
    ]


def test_partial_state_preserved_on_success():
    def first(state):
        return {**state, "partial": True, "status": "partial"}

    runner = rel.NodeRunner()
    result = runner.run("run-partial", [("a", first)])
    assert result.ok is True
    assert result.state["status"] == "partial"


def test_reliability_endpoint_in_developer_mode(tmp_path, monkeypatch):
    with _client(tmp_path, monkeypatch) as client:
        payload = client.get("/api/dev/reliability").json()
        assert payload["capabilities"]["idempotency"] is True
        assert payload["policy"]["retry"]["attempts"] >= 1


def test_dev_health_reports_idempotency(tmp_path, monkeypatch):
    with _client(tmp_path, monkeypatch) as client:
        caps = client.get("/api/dev/health").json()["capabilities"]
        assert caps["idempotency"] is True


def test_reliability_hidden_in_user_mode(tmp_path, monkeypatch):
    with _client(tmp_path, monkeypatch, mode="user") as client:
        assert client.get("/api/dev/reliability").status_code == 404
