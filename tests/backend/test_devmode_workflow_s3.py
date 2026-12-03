"""Developer-mode S12.27: declarative workflow graph + read-only endpoint.

Offline: building the graph only compiles pass-through stubs. No suppliers,
models or database are touched.
"""
from fastapi.testclient import TestClient

from stay_agent.devmode import workflow as dev_workflow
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


def test_spec_is_well_formed():
    spec = dev_workflow.graph_spec()
    assert dev_workflow.validate_spec(spec) == []
    ids = [node["id"] for node in spec["nodes"]]
    assert ids == [
        "interpret", "route", "parallel_recall", "quotes", "travel", "decide", "guard",
    ]
    assert spec["entry"] == "interpret" and spec["terminal"] == "guard"
    assert len(spec["edges"]) == 7
    for node in spec["nodes"]:
        assert node["label"] and node["kind"] and node["description"]
    repair = [e for e in spec["edges"] if e["kind"] == "repair"]
    assert repair == [{"source": "interpret", "target": "interpret",
                       "label": "repair", "kind": "repair"}]


def test_validate_flags_dangling_and_unreachable():
    bad = dev_workflow.graph_spec()
    bad["edges"] = bad["edges"] + [
        {"source": "route", "target": "ghost", "label": "", "kind": "normal"},
    ]
    problems = dev_workflow.validate_spec(bad)
    assert any(p.startswith("dangling_edge") for p in problems)


def test_engine_compiles_langgraph():
    engine = dev_workflow.engine_info()
    assert engine["name"] == "langgraph"
    assert engine["compiled"] is True
    assert isinstance(engine["version"], str) and engine["version"]
    assert engine["node_count"] >= 7
    assert engine["edge_count"] >= 7
    assert "graph TD" in engine["mermaid"]


def test_workflow_endpoint_in_developer_mode(tmp_path, monkeypatch):
    with _client(tmp_path, monkeypatch) as client:
        payload = client.get("/api/dev/workflow").json()
        assert payload["version"] == dev_workflow.WORKFLOW_VERSION
        assert [n["id"] for n in payload["nodes"]][0] == "interpret"
        assert payload["problems"] == []
        assert payload["engine"]["compiled"] is True
        assert payload["engine"]["name"] == "langgraph"


def test_dev_health_reports_workflow_capability(tmp_path, monkeypatch):
    with _client(tmp_path, monkeypatch) as client:
        dev = client.get("/api/dev/health").json()
        assert dev["capabilities"]["workflow"] is True


def test_workflow_hidden_in_user_mode(tmp_path, monkeypatch):
    with _client(tmp_path, monkeypatch, mode="user") as client:
        assert client.get("/api/dev/workflow").status_code == 404
