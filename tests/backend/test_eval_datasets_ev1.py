"""EV1 / S12.50: strict loading, schema and path-boundary tests for eval datasets.

All cases are offline and synthetic; no provider/model/DB is touched.
"""

from __future__ import annotations

import json
import socket

import pytest

from stay_agent.devmode import eval_datasets as ed


def requirement_record(**overrides):
    base = {
        "schema_version": ed.SCHEMA_VERSION,
        "dataset_version": "req-v1",
        "case_id": "req-1",
        "scenario_family": "simple",
        "primary_category": "simple",
        "tags": ["city", "poi"],
        "origin": "synthetic",
        "data_mode": "synthetic",
        "split": "dev",
        "messages": [{"role": "user", "content": "广州长隆附近 800 元以内"}],
        "reference_date": "2026-12-05",
        "timezone": "Asia/Shanghai",
        "expected": {"max_price_fen": 80000},
        "annotation_basis": "docs/spec.md#REF04",
        "review_status": "provisional",
    }
    base.update(overrides)
    return base


def replay_record(**overrides):
    base = {
        "schema_version": ed.SCHEMA_VERSION,
        "dataset_version": "replay-v1",
        "case_id": "replay-1",
        "origin": "historical",
        "data_mode": "real",
        "source_refs": ["obs-2026-12-03-1"],
        "captured_at": "2026-12-03T10:00:00+08:00",
        "source_status": {"rollinggo": "ok"},
        "quotes": [{"id": "q1", "price_fen": 52000, "score": None, "reviews": None}],
        "scoring_eligibility": {"ranking": False, "recall": True, "reason": "missing score/reviews"},
        "field_provenance": {"price_fen": "observed", "score": "missing"},
        "review_status": "auto_assisted",
    }
    base.update(overrides)
    return base


def workflow_record(**overrides):
    base = {
        "schema_version": ed.SCHEMA_VERSION,
        "dataset_version": "workflow-v1",
        "case_id": "wf-1",
        "scenario_family": "source_failure",
        "origin": "synthetic",
        "data_mode": "synthetic",
        "fault_injection": {"node": "quotes", "kind": "source_error", "source": "rollinggo"},
        "expected_terminal": "degraded",
        "expected_tool_calls": ["interpret", "recall"],
        "invariants": ["no_upstream_retry_after_budget"],
        "review_status": "provisional",
    }
    base.update(overrides)
    return base


def _dump(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n",
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize(
    "kind,factory,name",
    [("requirement", requirement_record, "req.jsonl"), ("replay", replay_record, "replay.jsonl"), ("workflow", workflow_record, "wf.jsonl")],
)
def test_valid_roundtrip(tmp_path, kind, factory, name):
    path = _dump(tmp_path / name, [factory()])
    rows = ed.load_dataset(kind, path, allowed_root=tmp_path)
    assert len(rows) == 1
    assert rows[0]["case_id"] == factory()["case_id"]


@pytest.mark.parametrize(
    "kind,factory,name,missing",
    [
        ("requirement", requirement_record, "req.jsonl", "messages"),
        ("replay", replay_record, "replay.jsonl", "source_status"),
        ("workflow", workflow_record, "wf.jsonl", "fault_injection"),
    ],
)
def test_missing_required_field(tmp_path, kind, factory, name, missing):
    record = factory()
    record.pop(missing)
    path = _dump(tmp_path / name, [record])
    with pytest.raises(ed.DatasetError) as excinfo:
        ed.load_dataset(kind, path, allowed_root=tmp_path)
    assert excinfo.value.code == "MISSING_FIELD"


def test_duplicate_case_id(tmp_path):
    path = _dump(tmp_path / "req.jsonl", [requirement_record(), requirement_record()])
    with pytest.raises(ed.DatasetError) as excinfo:
        ed.load_dataset("requirement", path, allowed_root=tmp_path)
    assert excinfo.value.code == "DUPLICATE_CASE_ID"


def test_replay_rejects_synthetic_origin(tmp_path):
    path = _dump(tmp_path / "replay.jsonl", [replay_record(origin="synthetic")])
    with pytest.raises(ed.DatasetError) as excinfo:
        ed.load_dataset("replay", path, allowed_root=tmp_path)
    assert excinfo.value.code == "WRONG_ORIGIN"


def test_workflow_requires_synthetic(tmp_path):
    path = _dump(tmp_path / "wf.jsonl", [workflow_record(data_mode="real")])
    with pytest.raises(ed.DatasetError) as excinfo:
        ed.load_dataset("workflow", path, allowed_root=tmp_path)
    assert excinfo.value.code == "WRONG_ORIGIN"


def test_replay_rejects_unknown_source(tmp_path):
    path = _dump(tmp_path / "replay.jsonl", [replay_record(source_status={"booking": "ok"})])
    with pytest.raises(ed.DatasetError) as excinfo:
        ed.load_dataset("replay", path, allowed_root=tmp_path)
    assert excinfo.value.code == "UNKNOWN_SOURCE"


def test_rejects_schema_version_mismatch(tmp_path):
    path = _dump(tmp_path / "req.jsonl", [requirement_record(schema_version="xunqi.eval.datasets.v0")])
    with pytest.raises(ed.DatasetError) as excinfo:
        ed.load_dataset("requirement", path, allowed_root=tmp_path)
    assert excinfo.value.code == "SCHEMA_VERSION_MISMATCH"


def test_rejects_bad_review_status(tmp_path):
    path = _dump(tmp_path / "req.jsonl", [requirement_record(review_status="gold")])
    with pytest.raises(ed.DatasetError) as excinfo:
        ed.load_dataset("requirement", path, allowed_root=tmp_path)
    assert excinfo.value.code == "INVALID_ENUM"


def test_rejects_split_leakage(tmp_path):
    rows = [
        requirement_record(case_id="a", scenario_family="multi_turn", split="dev"),
        requirement_record(case_id="b", scenario_family="multi_turn", split="test"),
    ]
    path = _dump(tmp_path / "req.jsonl", rows)
    with pytest.raises(ed.DatasetError) as excinfo:
        ed.load_dataset("requirement", path, allowed_root=tmp_path)
    assert excinfo.value.code == "SPLIT_LEAKAGE"


def test_rejects_invalid_json_line(tmp_path):
    path = tmp_path / "req.jsonl"
    path.write_text("{not json}\n", encoding="utf-8")
    with pytest.raises(ed.DatasetError) as excinfo:
        ed.load_dataset("requirement", path, allowed_root=tmp_path)
    assert excinfo.value.code == "INVALID_RECORD"


def test_rejects_path_outside_allowed_root(tmp_path):
    allowed = tmp_path / "public"
    allowed.mkdir()
    outside = _dump(tmp_path / "elsewhere" / "req.jsonl", [requirement_record()])
    with pytest.raises(ed.DatasetError) as excinfo:
        ed.load_dataset("requirement", outside, allowed_root=allowed)
    assert excinfo.value.code == "PATH_NOT_ALLOWED"


def test_rejects_unknown_kind(tmp_path):
    path = _dump(tmp_path / "x.jsonl", [requirement_record()])
    with pytest.raises(ed.DatasetError) as excinfo:
        ed.load_dataset("benchmark", path, allowed_root=tmp_path)
    assert excinfo.value.code == "UNKNOWN_KIND"


def test_write_dataset_validates_and_counts(tmp_path):
    target = tmp_path / "out" / "req.jsonl"
    written = ed.write_dataset("requirement", target, [requirement_record()], allowed_root=tmp_path)
    assert written == 1
    assert ed.load_dataset("requirement", target, allowed_root=tmp_path)[0]["case_id"] == "req-1"


def test_write_dataset_rejects_duplicate(tmp_path):
    target = tmp_path / "out" / "req.jsonl"
    with pytest.raises(ed.DatasetError) as excinfo:
        ed.write_dataset("requirement", target, [requirement_record(), requirement_record()], allowed_root=tmp_path)
    assert excinfo.value.code == "DUPLICATE_CASE_ID"


def test_summarize_counts(tmp_path):
    rows = ed.load_dataset(
        "requirement",
        _dump(
            tmp_path / "req.jsonl",
            [
                requirement_record(case_id="a", scenario_family="simple", split="dev"),
                requirement_record(case_id="b", scenario_family="multi_turn", split="test"),
            ],
        ),
        allowed_root=tmp_path,
    )
    summary = ed.summarize("requirement", rows)
    assert summary["records"] == 2
    assert summary["by_split"] == {"dev": 1, "test": 1}
    assert summary["scenario_families"] == 2


def test_loader_is_offline(tmp_path, monkeypatch):
    def _boom(*args, **kwargs):  # pragma: no cover - only fires on unexpected network
        raise AssertionError("loader must not open a socket")

    monkeypatch.setattr(socket.socket, "connect", _boom)
    path = _dump(tmp_path / "req.jsonl", [requirement_record()])
    rows = ed.load_dataset("requirement", path, allowed_root=tmp_path)
    assert len(rows) == 1
