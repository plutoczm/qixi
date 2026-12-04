"""EV4 / S12.58: developer evaluation-report workbench contracts.

Offline only. Reports are synthetic dicts written into the isolated runtime
directory; no run, model, supplier or personal database is touched.
"""
import json

import pytest
from fastapi.testclient import TestClient

import stay_agent.main as main_mod
from stay_agent.devmode import eval_reports
from stay_agent.main import create_app


@pytest.fixture(autouse=True)
def _isolate_runtime(monkeypatch, tmp_path):
    # Pin the runtime root per-test so reports written by one test never leak
    # into another test's listing.
    monkeypatch.setenv("XUNQI_RUNTIME_DIR", str(tmp_path))


def _client(tmp_path, monkeypatch, *, mode="developer"):
    monkeypatch.delenv("XUNQI_OPEN_MODE", raising=False)
    if mode is not None:
        monkeypatch.setenv("XUNQI_OPEN_MODE", mode)
    app = create_app(
        session_store=__import__("stay_agent.storage", fromlist=["SessionStore"]).SessionStore(tmp_path / "search.sqlite3"),
        web_root=tmp_path / "web",
    )
    return TestClient(app, base_url="http://127.0.0.1")


def _samples():
    return [
        {"case_id": "req-dev-000", "status": "ok", "error": None,
         "expected": {"nights": 1}, "predicted": {"nights": 1}},
        {"case_id": "req-dev-001", "status": "parse_error", "error": "ValueError:DATASET_CITY_UNSUPPORTED",
         "expected": {"nights": 2}, "predicted": None},
    ]


def _payload(*, dataset_version="xunqi.req.v1", split="dev", samples=None):
    samples = samples or _samples()
    return {
        "report_version": "xunqi.eval.report.v1",
        "generated_at": "2026-12-04T18:00:00",
        "config": {
            "dataset_kind": "requirement", "dataset_version": dataset_version, "split": split,
            "mode": "fake", "interpreter_id": "fake-heuristic", "reference_date": "2026-12-10",
            "scoring_version": "xunqi.eval.metrics.v1", "policy_digest": "default",
            "generator_version": "ev3.v1", "sample_order": [row["case_id"] for row in samples],
        },
        "dataset_summary": {"kind": "requirement", "records": len(samples)},
        "metrics": {"micro_f1": 0.5, "counts": {"samples": len(samples)}, "n_a": {}},
        "real_calls": 0, "fake_calls": 2,
        "sample_results": samples,
        "limitations": ["离线基线，非真实 LLM 准确率。"],
        "sanitised": True,
    }


def _write(report_id, payload):
    base = eval_reports.reports_root(main_mod.ROOT)
    base.mkdir(parents=True, exist_ok=True)
    (base / (report_id + ".json")).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def test_list_detail_and_export_in_developer_mode(tmp_path, monkeypatch):
    _write("requirement-dev-fake", _payload())
    with _client(tmp_path, monkeypatch) as client:
        listing = client.get("/api/dev/evaluations").json()
        assert listing["count"] == 1 and listing["real_calls_allowed"] is False
        row = listing["reports"][0]
        assert row["valid"] is True and row["id"] == "requirement-dev-fake"
        assert row["kind"] == "requirement" and row["n_samples"] == 2 and row["n_failures"] == 1
        assert row["real_calls"] == 0

        detail = client.get("/api/dev/evaluations/requirement-dev-fake").json()
        assert detail["config"]["dataset_version"] == "xunqi.req.v1"
        assert len(detail["sample_results"]) == 2

        js = client.get("/api/dev/evaluations/requirement-dev-fake/export?format=json")
        assert js.status_code == 200 and "attachment" in js.headers["content-disposition"]
        assert js.json()["report_version"] == "xunqi.eval.report.v1"

        csv_resp = client.get("/api/dev/evaluations/requirement-dev-fake/export?format=csv")
        assert csv_resp.status_code == 200
        assert csv_resp.headers["content-type"].startswith("text/csv")
        lines = csv_resp.text.strip().splitlines()
        assert lines[0] == "case_id,status,error,expected,predicted"
        assert len(lines) == 3


def test_invalid_format_rejected(tmp_path, monkeypatch):
    _write("requirement-dev-fake", _payload())
    with _client(tmp_path, monkeypatch) as client:
        assert client.get("/api/dev/evaluations/requirement-dev-fake/export?format=yaml").status_code == 422


def test_report_hidden_in_user_mode(tmp_path, monkeypatch):
    _write("requirement-dev-fake", _payload())
    with _client(tmp_path, monkeypatch, mode="user") as client:
        assert client.get("/api/dev/evaluations").status_code == 404
        assert client.get("/api/dev/evaluations/requirement-dev-fake").status_code == 404
        assert client.get("/api/dev/evaluations/requirement-dev-fake/export?format=csv").status_code == 404


def test_invalid_report_form_rejected(tmp_path, monkeypatch):
    _write("bad-report", {"report_version": "nope", "config": {}})
    with _client(tmp_path, monkeypatch) as client:
        listing = client.get("/api/dev/evaluations").json()
        assert listing["reports"][0] == {"id": "bad-report", "valid": False, "reason": "REPORT_INVALID"}
        assert client.get("/api/dev/evaluations/bad-report").status_code == 422


def test_illegal_report_id_rejected(tmp_path, monkeypatch):
    with _client(tmp_path, monkeypatch) as client:
        assert client.get("/api/dev/evaluations/weird id").status_code == 400


def test_no_arbitrary_path_via_loader(tmp_path):
    with pytest.raises(eval_reports.ReportError) as exc:
        eval_reports.load_report(main_mod.ROOT, "../secret")
    assert exc.value.code == "INVALID_REPORT_ID"


def test_compare_comparable_and_incomparable(tmp_path, monkeypatch):
    _write("report-a", _payload(dataset_version="xunqi.req.v1"))
    _write("report-b", _payload(dataset_version="xunqi.req.v1"))
    _write("report-c", _payload(dataset_version="xunqi.req.v2"))
    with _client(tmp_path, monkeypatch) as client:
        ok = client.get("/api/dev/evaluations/compare?a=report-a&b=report-b")
        assert ok.status_code == 200 and ok.json()["comparable"] is True
        bad = client.get("/api/dev/evaluations/compare?a=report-a&b=report-c")
        assert bad.status_code == 422
        assert bad.json()["error"]["code"] == "INCOMPARABLE"


def test_report_outside_root_not_listed(tmp_path):
    base = eval_reports.reports_root(main_mod.ROOT)
    base.mkdir(parents=True, exist_ok=True)
    (base.parent.parent / "stray.json").write_text(json.dumps(_payload()), encoding="utf-8")
    assert eval_reports.list_reports(main_mod.ROOT)["count"] == 0
