"""Developer-mode S12.26: node-level trace, redaction and read-only endpoints."""
import json

from fastapi.testclient import TestClient

from stay_agent import devmode
from stay_agent.devmode import trace as dev_trace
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


def test_redact_scrubs_phone_and_secret():
    dirty = {"phone": "13800138000", "note": "call 13900139000",
             "auth": "Bearer abc.def-123", "key": "sk-abcdefghijklmnop1234",
             "place_type": "城市"}
    clean = dev_trace.redact(dirty)
    assert clean["phone"] == "[redacted]"
    assert "13900139000" not in clean["note"]
    assert clean["auth"] == "[redacted]"
    assert clean["key"] == "[redacted]"
    assert clean["place_type"] == "城市"


def test_user_inputs_always_redacted():
    assert dev_trace.redact({"user_inputs": ["我要住两晚"]})["user_inputs"] == "[redacted]"


def test_span_records_elapsed(monkeypatch):
    recorder = dev_trace.TraceRecorder()
    monkeypatch.setattr(dev_trace, "_ACTIVE", recorder)
    dev_trace.start_run("run-span")
    with dev_trace.span("interpret", inputs=1):
        pass
    events = recorder.events("run-span")
    assert [event["phase"] for event in events] == ["enter", "exit"]
    assert "elapsed_ms" in events[1] and events[1]["elapsed_ms"] >= 0


def test_span_records_error(monkeypatch):
    recorder = dev_trace.TraceRecorder()
    monkeypatch.setattr(dev_trace, "_ACTIVE", recorder)
    dev_trace.start_run("run-err")
    try:
        with dev_trace.span("interpret"):
            raise ValueError("boom")
    except ValueError:
        pass
    events = recorder.events("run-err")
    assert events[-1]["phase"] == "error" and events[-1]["error"] == "ValueError"


def test_traces_endpoint_returns_redacted_events(tmp_path, monkeypatch):
    with _client(tmp_path, monkeypatch) as client:
        recorder = dev_trace.get_recorder()
        recorder.start("t-run")
        recorder.record("parallel_recall", "source", source="tuniu", status="unavailable",
                        http_used=0, reason="UNSUPPORTED_PLACE_TYPE", phone="13800138000")
        listing = client.get("/api/dev/traces").json()
        assert any(run["run_id"] == "t-run" for run in listing["runs"])
        assert all("label" in run and "event_count" in run for run in listing["runs"])
        detail = client.get("/api/dev/traces/t-run").json()
        assert detail["run_id"] == "t-run"
        assert any(event["phase"] == "source" and event["reason"] == "UNSUPPORTED_PLACE_TYPE"
                   for event in detail["events"])
        assert "13800138000" not in json.dumps(detail, ensure_ascii=False)


def test_trace_detail_missing_run_is_404(tmp_path, monkeypatch):
    with _client(tmp_path, monkeypatch) as client:
        response = client.get("/api/dev/traces/nope")
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "TRACE_NOT_FOUND"


def test_traces_hidden_in_user_mode(tmp_path, monkeypatch):
    with _client(tmp_path, monkeypatch, mode="user") as client:
        assert client.get("/api/dev/traces").status_code == 404
