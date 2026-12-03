"""BE6 / S12.47: the low-scale validation harness reports the expected shape.

Runs the harness in-process and asserts its invariants: a small synthetic matrix,
no real provider calls, separate accept/complete timings, an idempotent replay
that does not re-invoke the model, and honest scope notes.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load_harness():
    path = ROOT / "scripts" / "validate_low_scale.py"
    spec = importlib.util.spec_from_file_location("xunqi_validate_low_scale", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_low_scale_report_shape_and_invariants():
    module = _load_harness()
    report = module.run_validation(out_dir=None)

    matrix = {item["scenario"]: item for item in report["conversation_matrix"]}
    assert set(matrix) == {"normal", "duplicate_replay", "timeout", "cancel"}

    # No scenario may talk to a real provider.
    assert all(item["http_calls"] == 0 for item in matrix.values())

    # Accept latency is reported separately from completion latency.
    normal = matrix["normal"]
    assert normal["status"] == "succeeded"
    assert normal["complete_ms"] >= normal["accept_ms"] >= 0
    assert normal["generate_calls"] >= 1

    # A duplicate replay must be idempotent and not re-invoke the model.
    replay = matrix["duplicate_replay"]
    assert replay["replay_generate_calls"] == 0
    assert replay["replay_status"] == "succeeded"

    assert matrix["timeout"]["status"] == "timed_out"
    assert matrix["cancel"]["status"] == "cancelled"

    assert report["totals"]["real_provider_http_calls"] == 0
    assert report["totals"]["synthetic_operations"] >= 1
    assert "not a concurrency/QPS benchmark" in report["note"]
    assert report["deterministic_fault_coverage"]


def test_low_scale_writes_json_when_out_dir_given(tmp_path):
    module = _load_harness()
    module.run_validation(out_dir=str(tmp_path))
    written = tmp_path / "low_scale.json"
    assert written.is_file()
    import json

    payload = json.loads(written.read_text(encoding="utf-8"))
    assert payload["totals"]["real_provider_http_calls"] == 0
