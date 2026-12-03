"""Developer-mode S12.28: offline workflow evaluation + metrics endpoint.

Fully offline: the harness reuses the offline rule parser and pure ranking
engine; no supplier, model or live database is touched.
"""
import json
import socket

from fastapi.testclient import TestClient

from stay_agent.devmode import evaluation as dev_evaluation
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


def test_fixture_evaluation_reports_node_and_e2e_metrics():
    report = dev_evaluation.evaluate()
    assert report["version"] == dev_evaluation.EVAL_VERSION
    assert report["cases"] == 3
    node_ids = [row["node"] for row in report["node_metrics"]]
    assert node_ids == [node["id"] for node in dev_workflow.NODES]
    assert all(row["calls"] == 3 for row in report["node_metrics"])
    e2e = report["end_to_end"]
    assert e2e["interpret_accuracy"] == 1.0
    assert e2e["condition_complete_rate"] == 1.0
    assert e2e["decision_determinism"] is True
    assert 0.0 < e2e["degraded_rate"] < 1.0
    assert 0.0 < e2e["recall_coverage"] < 1.0


def test_metrics_endpoint_in_developer_mode(tmp_path, monkeypatch):
    with _client(tmp_path, monkeypatch) as client:
        payload = client.get("/api/dev/metrics").json()
        assert payload["version"] == dev_evaluation.EVAL_VERSION
        assert len(payload["node_metrics"]) == len(dev_workflow.NODES)
        assert set(payload["end_to_end"]) == {
            "interpret_accuracy", "recall_coverage", "degraded_rate",
            "decision_determinism", "condition_complete_rate",
        }
        assert client.get("/api/dev/health").json()["capabilities"]["evaluation"] is True


def test_metrics_hidden_in_user_mode(tmp_path, monkeypatch):
    with _client(tmp_path, monkeypatch, mode="user") as client:
        assert client.get("/api/dev/metrics").status_code == 404


def test_load_dataset_and_evaluate_file(tmp_path):
    path = tmp_path / "captured.jsonl"
    path.write_text(
        json.dumps({
            "case_id": "real-1",
            "user_inputs": ["广州 明天 住2晚 1间房 每房2成人 无儿童 每房每晚700元"],
            "expect": {"nights": 2, "rooms": 1, "adults": 2, "budget_fen": 70000},
        }, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    report = dev_evaluation.evaluate_file(path)
    assert report["cases"] == 1
    assert report["source"] == "dataset:captured.jsonl"
    assert report["end_to_end"]["interpret_accuracy"] == 1.0


def test_load_dataset_rejects_missing_user_inputs(tmp_path):
    path = tmp_path / "bad.jsonl"
    path.write_text(json.dumps({"case_id": "x"}) + "\n", encoding="utf-8")
    try:
        dev_evaluation.load_dataset(path)
    except ValueError as error:
        assert "user_inputs" in str(error)
    else:  # pragma: no cover - the loader must reject this
        raise AssertionError("expected ValueError")


def test_evaluation_makes_no_network_calls(monkeypatch):
    def _blocked(*args, **kwargs):
        raise AssertionError("network access attempted during offline evaluation")

    monkeypatch.setattr(socket, "create_connection", _blocked)
    monkeypatch.setattr(socket.socket, "connect", _blocked)
    report = dev_evaluation.evaluate()
    assert report["cases"] == 3


def test_resilience_probe_reflects_retry_policy():
    no_retry = dev_evaluation.resilience_probe({"retry": {"attempts": 1}})
    assert no_retry["transient"]["ok"] is False
    with_retry = dev_evaluation.resilience_probe({"retry": {"attempts": 2}})
    assert with_retry["transient"]["ok"] is True
    assert with_retry["transient"]["retries"] >= 1
    assert with_retry["hard_failure"]["ok"] is False
    assert with_retry["hard_failure"]["compensations"]


def test_evaluate_reports_policy_and_resilience():
    report = dev_evaluation.evaluate(policy={"retry": {"attempts": 3}})
    assert report["policy"]["retry"]["attempts"] == 3


def _status_case(status, expected):
    return {
        "case_id": "status-" + "-".join(sorted(status)),
        "user_inputs": ["广州 明天 住1晚 1间房 每房2成人 无儿童"],
        "expect": {"nights": 1, "rooms": 1, "adults": 2, "children_count": 0},
        "source_status": status,
        "expected_sources": expected,
        "quotes": [{"id": "q1", "fen": 50000, "score": 45, "reviews": 10}],
    }


def test_degraded_rate_only_counts_real_failures():
    ok = _status_case({"rollinggo": "ok", "tuniu": "ok", "flyai": "ok"},
                      ["rollinggo", "tuniu", "flyai"])
    empty = _status_case({"rollinggo": "ok", "tuniu": "empty", "flyai": "ok"},
                         ["rollinggo", "tuniu", "flyai"])
    failed = _status_case({"rollinggo": "error:TIMEOUT", "tuniu": "ok", "flyai": "ok"},
                          ["rollinggo", "tuniu", "flyai"])
    skipped = _status_case({"rollinggo": "ok", "tuniu": "skipped_cap", "flyai": "ok"},
                           ["rollinggo", "flyai"])
    report = dev_evaluation.evaluate(cases=(ok, empty, failed, skipped))
    e2e = report["end_to_end"]
    # a successful-but-empty source is NOT degradation; skipped_cap is planned, not failure
    assert e2e["degraded_rate"] == 0.25
    assert e2e["recall_coverage"] == 0.8335
    assert report["source_health"]["errors"] == {"error:TIMEOUT": 1}


def test_legacy_case_without_status_still_evaluates():
    legacy = {
        "case_id": "legacy",
        "user_inputs": ["广州 明天 住1晚 1间房 每房2成人 无儿童"],
        "expect": {"nights": 1, "rooms": 1, "adults": 2, "children_count": 0},
        "sources": {"rollinggo": True, "tuniu": False, "flyai": True},
        "quotes": [{"id": "q1", "fen": 50000, "score": 45, "reviews": 10}],
    }
    report = dev_evaluation.evaluate(cases=(legacy,))
    assert report["end_to_end"]["degraded_rate"] == 1.0
    assert report["end_to_end"]["recall_coverage"] == 0.667
    assert report["resilience"]["transient"]["ok"] is True
