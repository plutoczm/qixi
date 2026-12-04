"""EV3 (S12.55–S12.57) 评测执行器、指标、报告与 CLI 的离线验收。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = ROOT / "datasets" / "evaluation"
REAL = ROOT / "runtime" / "evaluation"

from stay_agent.devmode import eval_datasets as ed  # noqa: E402
from stay_agent.devmode import eval_execution as ex  # noqa: E402
from stay_agent.devmode import eval_metrics as em  # noqa: E402
from stay_agent.devmode import eval_report as er  # noqa: E402


def _req_record(case_id: str, dest_name: str, *, split: str = "dev") -> dict:
    return {
        "case_id": case_id,
        "primary_category": "simple",
        "split": split,
        "reference_date": "2026-12-10",
        "messages": [{"role": "user", "content": "帮我找住宿"}],
        "expected": {"destination": {"name": dest_name, "place_type": "city"}},
    }


def _blank_conditions(**overrides) -> dict:
    cond = {f: (None if f in ("destination", "checkin", "checkout", "nights", "rooms", "adults", "budget") else [])
            for f in ex.FIELDS}
    cond.update(overrides)
    return cond


def _ok_pred(case_id: str, dest_name: str) -> ex.Prediction:
    return ex.Prediction(status=ex.STATUS_OK, conditions=_blank_conditions(
        destination={"name": dest_name, "place_type": "city"}))


def _replay_record(case_id: str) -> dict:
    """A minimal historical replay record with no scoreable quotes.

    Keeps the test self-contained: the real cleaned replay lives under the
    Git-ignored ``runtime/`` tree and is absent in a clean source copy.
    """
    return {
        "schema_version": "xunqi.eval.datasets.v1",
        "dataset_version": "xunqi.replay.cleaned.v1",
        "case_id": case_id,
        "origin": "historical",
        "data_mode": "real",
        "source_refs": ["rollinggo"],
        "captured_at": "2026-12-03T00:00:00+08:00",
        "source_status": {},
        "quotes": [{"id": "q1", "fen": 70000, "score": None, "reviews": None}],
        "scoring_eligibility": {"ranking": False, "recall": True},
        "field_provenance": {"score": "missing", "reviews": "missing", "distance_m": "missing"},
        "review_status": "provisional",
    }


def _load_replay(tmp_path: Path):
    """Load the real cleaned replay when present, else a synthetic stand-in."""
    real = REAL / "replay" / "cleaned-replay.jsonl"
    if real.is_file():
        return ed.load_dataset("replay", real, allowed_root=REAL)
    records = [_replay_record("replay-synth-1"), _replay_record("replay-synth-2")]
    path = tmp_path / "cleaned-replay.jsonl"
    ed.write_dataset("replay", path, records, allowed_root=tmp_path)
    return ed.load_dataset("replay", path, allowed_root=tmp_path)


# --------------------------------------------------------------------------- #
# 1) metric arithmetic from a hand-built fixture
# --------------------------------------------------------------------------- #
def test_requirement_metric_math_is_exact():
    records = [_req_record("a", "广州"), _req_record("b", "深圳")]
    scripted = ex.ScriptedInterpreter({"a": _ok_pred("a", "广州"), "b": _ok_pred("b", "广州")})
    run = ex.run_requirement(records, scripted)
    m = em.compute_metrics(run)
    # a: TP=1 ; b: FP=1 + FN=1  -> micro P=R=0.5, F1=0.5; exact=1/3; full=0.5
    assert m["micro_precision"] == pytest.approx(0.5)
    assert m["micro_recall"] == pytest.approx(0.5)
    assert m["micro_f1"] == pytest.approx(0.5)
    assert m["field_exact_match_rate"] == pytest.approx(0.3333, abs=1e-4)
    assert m["full_condition_match_rate"] == pytest.approx(0.5)


def test_status_vocabulary_stays_distinct():
    records = [_req_record(i, "广州") for i in ("a", "b", "c", "d", "e")]
    scripted = ex.ScriptedInterpreter({
        "a": ex.Prediction(status=ex.STATUS_EMPTY),
        "b": ex.Prediction(status=ex.STATUS_FAILED, error="boom"),
        "c": ex.Prediction(status=ex.STATUS_NOT_CALLED),
        "d": ex.Prediction(status=ex.STATUS_MISSING),
        "e": ex.Prediction(status=ex.STATUS_NOT_RUN, error="real_llm_inference_not_authorized"),
    })
    run = ex.run_requirement(records, scripted)
    statuses = {s.case_id: s.status for s in run.samples}
    assert statuses == {
        "a": "empty", "b": "failed", "c": "not_called", "d": "missing", "e": "not_run",
    }
    m = em.compute_metrics(run)
    assert set(m["counts"]["status_counts"]) == {"empty", "failed", "not_called", "missing", "not_run"}
    # not_run sample is N/A, never a silent pass
    not_run = next(s for s in run.samples if s.case_id == "e")
    assert not_run.n_a.get("all_requirement_metrics") == "real_llm_not_authorized"


# --------------------------------------------------------------------------- #
# 2) three modes isolated, zero upstream
# --------------------------------------------------------------------------- #
def test_three_modes_run_isolated_with_zero_upstream(tmp_path):
    req = ed.load_dataset("requirement", PUBLIC / "requirement.dev.jsonl", allowed_root=PUBLIC)
    rep = _load_replay(tmp_path)
    wf = ed.load_dataset("workflow", PUBLIC / "workflow.jsonl", allowed_root=PUBLIC)

    r_req = ex.run_requirement(req, ex.HeuristicInterpreter())
    r_rep = ex.run_replay(rep)
    r_wf = ex.run_workflow(wf)

    assert r_req.real_calls == 0 and r_req.fake_calls == len(req)
    assert r_rep.real_calls == 0 and r_rep.fake_calls == 0
    assert r_wf.real_calls == 0
    assert ex.NotRunInterpreter()(req[0]).status == ex.STATUS_NOT_RUN


# --------------------------------------------------------------------------- #
# 3) workflow terminal + invariants
# --------------------------------------------------------------------------- #
def test_workflow_terminal_and_invariants_all_pass():
    wf = ed.load_dataset("workflow", PUBLIC / "workflow.jsonl", allowed_root=PUBLIC)
    run = ex.run_workflow(wf)
    m = em.compute_metrics(run)
    assert m["terminal_match_rate"] == pytest.approx(1.0)
    assert m["invariant_pass_rate"] == pytest.approx(1.0)
    assert m["idempotency_correctness"] == pytest.approx(1.0)
    assert m["real_calls"] == 0
    # source_error + empty_result families attempt a (fake) upstream once each
    assert m["fake_calls"] == 10


def test_replay_keeps_missing_and_na_distinct(tmp_path):
    rep = _load_replay(tmp_path)
    run = ex.run_replay(rep)
    m = em.compute_metrics(run)
    assert m["ranking_scoreable_rows"] == 0
    assert m["n_a"]["p_at_5"] == "no_independent_relevance_label"
    assert m["n_a"]["ndcg_at_5"] == "no_independent_relevance_label"
    assert m["n_a"]["identity_match_accuracy"] == "no_independent_entity_label"
    # source_status not recorded stays flagged missing, never fabricated as success
    assert any(s.meta["source_status_recorded"] is False for s in run.samples)


# --------------------------------------------------------------------------- #
# 4) report reproducibility + comparison
# --------------------------------------------------------------------------- #
def _config(mode: str, interpreter_id: str, records) -> er.RunConfig:
    return er.RunConfig(
        dataset_kind="requirement", dataset_version=records[0]["dataset_version"],
        split="dev", mode=mode, interpreter_id=interpreter_id,
        reference_date="2026-12-10", sample_order=tuple(r["case_id"] for r in records))


def _report(records, interpreter, mode):
    run = ex.run_requirement(records, interpreter)
    metrics = em.compute_metrics(run)
    cfg = _config(mode, getattr(interpreter, "id", mode), records)
    return er.build_report(config=cfg, run=run, metrics=metrics,
                           errors=em.error_analysis(run), dataset_summary=ed.summarize("requirement", records))


def test_report_is_reproducible_same_condition():
    records = ed.load_dataset("requirement", PUBLIC / "requirement.dev.jsonl", allowed_root=PUBLIC)
    a = _report(records, ex.HeuristicInterpreter(), "fake")
    b = _report(records, ex.HeuristicInterpreter(), "fake")
    assert a["metrics"] == b["metrics"]
    assert a["config"]["sample_order"] == b["config"]["sample_order"]
    assert a["real_calls"] == 0


def test_compare_reports_comparable_then_refuses_incomparable():
    records = ed.load_dataset("requirement", PUBLIC / "requirement.dev.jsonl", allowed_root=PUBLIC)
    rule = _report(records, ex.RuleInterpreter(today=__import__("datetime").date(2026, 12, 10)), "rule")
    fake = _report(records, ex.HeuristicInterpreter(), "fake")
    diff = er.compare_reports(rule, fake)
    assert diff["comparable"] is True
    assert "micro_f1" in diff["metric_deltas"]
    assert isinstance(diff["changed_samples"], list)

    # different split/version -> explicit refusal, never a silent delta
    bad = json.loads(json.dumps(fake))
    bad["config"]["split"] = "test"
    with pytest.raises(er.IncomparableError):
        er.compare_reports(rule, bad)


# --------------------------------------------------------------------------- #
# 5) CLI smoke (real subprocess, offline)
# --------------------------------------------------------------------------- #
def test_cli_workflow_smoke(tmp_path):
    out = tmp_path / "wf-report.json"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(ROOT / "scripts" / "evaluation" / "run_offline_eval.py"),
         "--kind", "workflow", "--out", str(out)],
        cwd=str(ROOT), capture_output=True, text=True, timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["real_calls"] == 0
    assert payload["metrics"]["terminal_match_rate"] == pytest.approx(1.0)


def test_cli_compare_incomparable_exit_code(tmp_path):
    records = ed.load_dataset("requirement", PUBLIC / "requirement.dev.jsonl", allowed_root=PUBLIC)
    a = er.save_report(_report(records, ex.HeuristicInterpreter(), "fake"), tmp_path / "a.json")
    b = _report(records, ex.HeuristicInterpreter(), "fake")
    b["config"]["scoring_version"] = "different"
    b_path = er.save_report(b, tmp_path / "b.json")
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(ROOT / "scripts" / "evaluation" / "run_offline_eval.py"),
         "--compare", str(a), str(b_path)],
        cwd=str(ROOT), capture_output=True, text=True, timeout=120,
    )
    assert proc.returncode == 2
    assert "comparable" in proc.stdout


def test_rule_interpreter_errors_offline_without_upstream(tmp_path):
    # 规则解析器只覆盖广州子集；对其它城市应诚实报错/缺字段，绝不触达上游。
    record = _req_record("x", "北京")
    pred = ex.RuleInterpreter(today=__import__("datetime").date(2026, 12, 10))(record)
    assert pred.status in (ex.STATUS_OK, ex.STATUS_PARSE_ERROR)
    # 无论解释器是否成功，执行器都不会发起真实调用
    run = ex.run_requirement([record], ex.RuleInterpreter(today=__import__("datetime").date(2026, 12, 10)))
    assert run.real_calls == 0
