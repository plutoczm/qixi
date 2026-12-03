"""Developer-mode S1: mode resolution, health flag and dev-router gating.

All offline: no supplier credentials, no external HTTP, no real provider calls.
"""
import json

from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.middleware.trustedhost import TrustedHostMiddleware
import pytest

from stay_agent import devmode
from stay_agent.devmode import trace as dev_trace
from stay_agent.devmode.routes import build_dev_router
from stay_agent.http_boundary import LocalRequestGuard
from stay_agent.main import create_app
from stay_agent.storage import SessionStore


def test_resolve_default_user(tmp_path):
    assert devmode.resolve_open_mode(tmp_path, {}) == "user"


def test_resolve_env_override(tmp_path):
    assert devmode.resolve_open_mode(tmp_path, {"XUNQI_OPEN_MODE": "developer"}) == "developer"
    assert devmode.resolve_open_mode(tmp_path, {"XUNQI_OPEN_MODE": "bogus"}) == "user"


def test_persisted_open_mode(tmp_path):
    devmode.save_open_mode(tmp_path, "developer")
    assert devmode.resolve_open_mode(tmp_path, {}) == "developer"
    assert json.loads(devmode.settings_path(tmp_path).read_text(encoding="utf-8"))["open_mode"] == (
        "developer"
    )


def test_save_rejects_invalid_mode(tmp_path):
    with pytest.raises(ValueError):
        devmode.save_open_mode(tmp_path, "production")


def test_dev_unlocked_truthy():
    assert devmode.dev_unlocked({"XUNQI_DEV_UNLOCK": "1"}) is True
    assert devmode.dev_unlocked({"XUNQI_DEV_UNLOCK": "no"}) is False


def test_null_recorder_is_noop():
    dev_trace.set_recorder(dev_trace.NullRecorder())
    recorder = dev_trace.get_recorder()
    assert recorder.enabled is False
    assert recorder.start() == "-"
    assert recorder.record("node", "enter") is None
    assert recorder.events() == []


def test_trace_recorder_collects_events():
    recorder = dev_trace.TraceRecorder()
    run_id = recorder.start("run-1")
    recorder.record("interpret", "enter", tokens=12)
    recorder.record("interpret", "exit", status="ok")
    assert run_id == "run-1"
    assert recorder.runs() == ["run-1"]
    assert [event["phase"] for event in recorder.events("run-1")] == ["enter", "exit"]


def _app_client(tmp_path, monkeypatch, *, mode=None, unlock=None):
    monkeypatch.delenv("XUNQI_OPEN_MODE", raising=False)
    monkeypatch.delenv("XUNQI_DEV_UNLOCK", raising=False)
    if mode is not None:
        monkeypatch.setenv("XUNQI_OPEN_MODE", mode)
    if unlock is not None:
        monkeypatch.setenv("XUNQI_DEV_UNLOCK", unlock)
    app = create_app(
        session_store=SessionStore(tmp_path / "search.sqlite3"),
        web_root=tmp_path / "web",
    )
    return TestClient(app, base_url="http://127.0.0.1")


def _router_client(root, monkeypatch, *, unlock=None):
    monkeypatch.delenv("XUNQI_DEV_UNLOCK", raising=False)
    if unlock is not None:
        monkeypatch.setenv("XUNQI_DEV_UNLOCK", unlock)
    app = FastAPI()
    app.add_middleware(LocalRequestGuard)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    app.include_router(build_dev_router(root))
    return TestClient(app, base_url="http://127.0.0.1")


def test_user_mode_hides_dev_endpoints(tmp_path, monkeypatch):
    with _app_client(tmp_path, monkeypatch, mode="user") as client:
        health = client.get("/api/health").json()
        assert health["features"]["developer_mode"] is False
        assert client.get("/api/dev/health").status_code == 404


def test_developer_mode_exposes_dev_health(tmp_path, monkeypatch):
    with _app_client(tmp_path, monkeypatch, mode="developer") as client:
        health = client.get("/api/health").json()
        assert health["features"]["developer_mode"] is True
        dev = client.get("/api/dev/health").json()
        assert dev["status"] == "ok" and dev["mode"] == "developer"
        assert dev["capabilities"]["trace"] is True


def test_dev_settings_enables_developer_from_settings(tmp_path, monkeypatch):
    with _router_client(tmp_path, monkeypatch) as client:
        response = client.post("/api/dev/settings", json={"open_mode": "developer"})
        assert response.status_code == 200
        assert response.json()["open_mode"] == "developer"


def test_dev_settings_allows_downgrade_to_user(tmp_path, monkeypatch):
    with _router_client(tmp_path, monkeypatch) as client:
        response = client.post("/api/dev/settings", json={"open_mode": "user"})
        assert response.status_code == 200 and response.json()["open_mode"] == "user"


def test_dev_settings_unlock_persists(tmp_path, monkeypatch):
    with _router_client(tmp_path, monkeypatch, unlock="1") as client:
        response = client.post("/api/dev/settings", json={"open_mode": "developer"})
        assert response.status_code == 200
    assert devmode.resolve_open_mode(tmp_path, {}) == "developer"


def test_dev_settings_rejects_unknown_mode(tmp_path, monkeypatch):
    with _router_client(tmp_path, monkeypatch, unlock="1") as client:
        response = client.post("/api/dev/settings", json={"open_mode": "prod"})
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "INVALID_OPEN_MODE"
