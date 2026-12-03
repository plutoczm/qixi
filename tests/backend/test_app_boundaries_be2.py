"""BE2 backend boundaries: config/runtime-directory isolation, lifecycle, error map.

Covers S12.35 (typed config validation, isolated runtime directory, resource
lifecycle) and S12.36 (unified error boundary: 422/404/409/429/expired plus a
health endpoint that never leaks credentials).  Every service is injected; no
outbound request and no personal-runtime write happens (see root ``conftest``).
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from stay_agent.app_context import AppConfig, build_app_context, ConfigurationError
from stay_agent.conversation_store import ConversationError
from stay_agent.main import create_app
from stay_agent.storage import SessionError

FUTURE_SEARCH = {"place": "上海", "check_in": "2030-01-01", "check_out": "2030-01-02"}


class _FakeProvider:
    """Minimal injected quote provider; never performs I/O."""

    def __init__(self, search_error: Exception | None = None) -> None:
        self.search_error = search_error
        self.calls = 0

    def credential_configured(self) -> bool:
        return True

    def search(self, query, sessions):
        self.calls += 1
        if self.search_error is not None:
            raise self.search_error
        raise AssertionError("fake provider should not return a real search result")


class _LifecycleConversation:
    def __init__(self, code: str | None = None) -> None:
        self.code = code
        self.events: list[str] = []

    def recover(self) -> None:
        self.events.append("recover")

    def close(self) -> None:
        self.events.append("close")

    def view(self, conversation_id: str):
        raise ConversationError(self.code or "CONVERSATION_NOT_FOUND")


class _Closer:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


# --------------------------------------------------------------------------- S12.35
def test_config_rejects_invalid_data_mode(monkeypatch):
    monkeypatch.setenv("XUNQI_DATA_MODE", "bogus")
    with pytest.raises(ConfigurationError, match="INVALID_DATA_MODE"):
        AppConfig.from_env()


def test_config_rejects_invalid_hotel_source(monkeypatch):
    monkeypatch.setenv("XUNQI_DATA_MODE", "live")
    monkeypatch.setenv("XUNQI_HOTEL_SOURCE", "bogus")
    with pytest.raises(ConfigurationError, match="INVALID_HOTEL_SOURCE"):
        create_app()


def test_runtime_dir_isolates_default_stores(monkeypatch, tmp_path):
    monkeypatch.setenv("XUNQI_RUNTIME_DIR", str(tmp_path))
    config = AppConfig.from_env()
    ctx = build_app_context(service=_FakeProvider(), config=config, root=tmp_path / "root")
    assert ctx.runtime_root == tmp_path
    assert ctx.sessions.path == tmp_path / "search.sqlite3"
    assert ctx.conversation.store.path == tmp_path / "conversations.sqlite3"
    # Importing / assembling must not touch the personal repository runtime.
    assert not (tmp_path / "root" / "runtime").exists()


def test_lifecycle_recovers_once_and_releases_resources():
    conversation = _LifecycleConversation()
    recall = _Closer()
    branch_walk = _Closer()
    app = create_app(
        service=_FakeProvider(),
        conversation_service=conversation,
        recall_service=recall,
        branch_walk_service=branch_walk,
    )
    with TestClient(app, base_url="http://127.0.0.1"):
        assert conversation.events == ["recover"]
    assert conversation.events == ["recover", "close"]
    assert recall.closed and branch_walk.closed


# --------------------------------------------------------------------------- S12.34
def test_route_groups_are_assembled():
    app = create_app(service=_FakeProvider())
    paths = {getattr(route, "path", None) for route in app.routes}
    for expected in (
        "/api/health",
        "/api/search",
        "/api/conversations",
        "/api/places/resolve",
        "/api/branch-walk/batch",
    ):
        assert expected in paths, expected
    # The developer-tool group is mounted as a sub-router; in user mode its
    # endpoints exist but are gated with a structured DEV_DISABLED 404.
    with TestClient(app, base_url="http://127.0.0.1") as client:
        response = client.get("/api/dev/health")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "DEV_DISABLED"


def test_injected_service_is_used():
    provider = _FakeProvider(search_error=SessionError("SEARCH_NOT_FOUND"))
    app = create_app(service=provider)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        response = client.post("/api/search", json=FUTURE_SEARCH)
    assert provider.calls == 1
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "SEARCH_NOT_FOUND"


# --------------------------------------------------------------------------- S12.36
def test_validation_error_maps_to_422():
    app = create_app(service=_FakeProvider())
    with TestClient(app, base_url="http://127.0.0.1") as client:
        response = client.post("/api/search", json={})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_INPUT"


def test_unknown_api_returns_structured_404():
    app = create_app(service=_FakeProvider())
    with TestClient(app, base_url="http://127.0.0.1") as client:
        response = client.get("/api/does-not-exist")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_expired_session_maps_to_410():
    provider = _FakeProvider(search_error=SessionError("SEARCH_EXPIRED"))
    app = create_app(service=provider)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        response = client.post("/api/search", json=FUTURE_SEARCH)
    assert response.status_code == 410
    assert response.json()["error"]["code"] == "SEARCH_EXPIRED"


@pytest.mark.parametrize(
    ("code", "status"),
    [
        ("REVISION_CONFLICT", 409),
        ("MODEL_BUSY", 429),
        ("CONVERSATION_NOT_FOUND", 404),
        ("CONVERSATION_EXPIRED", 410),
        ("SENSITIVE_INPUT", 422),
    ],
)
def test_conversation_error_mapping(code, status):
    app = create_app(service=_FakeProvider(), conversation_service=_LifecycleConversation(code))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        response = client.get("/api/conversations/abc")
    assert response.status_code == status
    assert response.json()["error"]["code"] == code


def test_health_reports_no_secret_and_never_upstream():
    app = create_app(service=_FakeProvider())
    with TestClient(app, base_url="http://127.0.0.1") as client:
        response = client.get("/api/health")
    assert response.status_code == 200
    text = response.text
    assert "sk-" not in text.lower()
    assert "api_key" not in text
    body = response.json()
    assert body["status"] in {"ok", "degraded"}
    for channel in body["channels"].values():
        assert isinstance(channel.get("configured"), bool)
