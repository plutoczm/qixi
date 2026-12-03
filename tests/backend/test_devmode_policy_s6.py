"""Developer-mode S12.30: validated workflow policy / DSL."""
import json

from fastapi.testclient import TestClient

from stay_agent.devmode import policy as dev_policy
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


def test_default_policy_is_valid_and_copied():
    assert dev_policy.validate_policy(dev_policy.DEFAULT_POLICY) == []
    merged = dev_policy.merge_policy()
    assert merged == dev_policy.DEFAULT_POLICY
    assert merged is not dev_policy.DEFAULT_POLICY


def test_unknown_group_and_key_rejected():
    assert "unknown_group:bogus" in dev_policy.validate_policy({"bogus": {"x": 1}})
    assert "unknown_key:retry.nope" in dev_policy.validate_policy({"retry": {"nope": 1}})


def test_wrong_type_and_range_rejected():
    assert "wrong_type:retry.attempts" in dev_policy.validate_policy(
        {"retry": {"attempts": "two"}}
    )
    assert "out_of_range:retry.attempts" in dev_policy.validate_policy(
        {"retry": {"attempts": 99}}
    )
    assert "wrong_type:degradation.allow_partial" in dev_policy.validate_policy(
        {"degradation": {"allow_partial": 1}}
    )


def test_valid_override_merges():
    merged = dev_policy.merge_policy({"retry": {"attempts": 3}})
    assert merged["retry"]["attempts"] == 3
    assert merged["retry"]["backoff_ms"] == 0
    assert merged["idempotency"]["capacity"] == 256


def test_merge_rejects_invalid():
    try:
        dev_policy.merge_policy({"retry": {"attempts": 0}})
    except ValueError as exc:
        assert "out_of_range" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("expected ValueError")


def test_load_policy_from_file(tmp_path):
    path = tmp_path / "policy.json"
    path.write_text(json.dumps({"idempotency": {"ttl_s": 60}}), encoding="utf-8")
    merged = dev_policy.load_policy(path)
    assert merged["idempotency"]["ttl_s"] == 60


def test_policy_endpoint_in_developer_mode(tmp_path, monkeypatch):
    from stay_agent import main as m

    dev_policy.reset_override(m.ROOT)
    try:
        with _client(tmp_path, monkeypatch) as client:
            payload = client.get("/api/dev/policy").json()
            assert payload["default"]["retry"]["attempts"] == 2
            assert 1 <= payload["effective"]["retry"]["attempts"] <= 5
            assert payload["source"] in ("default", "file")
            assert payload["editable"] is True
    finally:
        dev_policy.reset_override(m.ROOT)


def test_save_load_reset_override_roundtrip(tmp_path):
    effective = dev_policy.save_override(tmp_path, {"retry": {"attempts": 3}})
    assert effective["retry"]["attempts"] == 3
    assert dev_policy.policy_path(tmp_path).exists()
    assert dev_policy.load_effective(tmp_path)["retry"]["attempts"] == 3
    reset = dev_policy.reset_override(tmp_path)
    assert reset["retry"]["attempts"] == 2
    assert not dev_policy.policy_path(tmp_path).exists()


def test_save_override_rejects_invalid(tmp_path):
    try:
        dev_policy.save_override(tmp_path, {"retry": {"attempts": 0}})
    except ValueError as exc:
        assert "out_of_range" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("expected ValueError")


def test_put_policy_endpoint_saves_and_rejects(tmp_path, monkeypatch):
    from stay_agent import main as m

    dev_policy.reset_override(m.ROOT)
    try:
        with _client(tmp_path, monkeypatch) as client:
            ok = client.put("/api/dev/policy", json={"retry": {"attempts": 4}})
            assert ok.status_code == 200
            body = ok.json()
            assert body["effective"]["retry"]["attempts"] == 4
            assert body["source"] == "file"
            bad = client.put("/api/dev/policy", json={"retry": {"attempts": 0}})
            assert bad.status_code == 422
            assert bad.json()["error"]["code"] == "POLICY_INVALID"
            reset = client.post("/api/dev/policy/reset")
            assert reset.status_code == 200
            assert reset.json()["effective"]["retry"]["attempts"] == 2
            assert reset.json()["source"] == "default"
    finally:
        dev_policy.reset_override(m.ROOT)


def test_dev_health_reports_dsl(tmp_path, monkeypatch):
    with _client(tmp_path, monkeypatch) as client:
        caps = client.get("/api/dev/health").json()["capabilities"]
        assert caps["dsl"] is True


def test_policy_hidden_in_user_mode(tmp_path, monkeypatch):
    with _client(tmp_path, monkeypatch, mode="user") as client:
        assert client.get("/api/dev/policy").status_code == 404
