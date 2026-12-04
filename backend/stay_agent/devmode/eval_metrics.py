"""Evaluation metrics and per-sample error analysis (EV3 / S12.56).

Definitions (all documented so the denominators are auditable):

* **Field set matching.** For each sample the *expected* field set is the
  canonical fields whose expected value is present (not null / not an empty
  list); the *predicted* set is the same over the interpreter output. Per field:
  a matching present pair is a true positive, a present-but-wrong pair counts as
  one false positive **and** one false negative, expected-only is a false
  negative, predicted-only is a false positive. Micro P/R/F1 pool these over all
  samples; macro P/R/F1 average the per-sample scores (samples with no expected
  and no predicted field are excluded from that average).
* **Tolerance.** Numeric and date fields compare exactly; list fields compare as
  sets; ``budget`` compares as ``(amount_fen, normalised_basis)``.
* No independent identity / relevance labels exist, so identity-match accuracy
  and P@5/NDCG@5 are **N/A** (never fabricated). Ranking only scores rows with a
  real ``score``/``reviews``; with none recorded it stays N/A.
* Token / cost / latency are only computed when actually recorded, otherwise
  N/A.
* ``empty`` / ``failed`` / ``not_called`` / ``missing`` / ``not_run`` are counted
  separately and never become a pass.
"""

from __future__ import annotations

from typing import Any, Mapping

from .eval_execution import FIELDS, RunResult, STATUS_OK

SCORING_VERSION = "xunqi.eval.metrics.v1"


def _present(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, (list, tuple, set, dict)) and len(value) == 0:
        return False
    return True


def _destination_matches(exp: Any, pred: Any) -> bool:
    if not isinstance(exp, Mapping) or not isinstance(pred, Mapping):
        return False
    if (exp.get("name"), exp.get("place_type")) != (pred.get("name"), pred.get("place_type")):
        return False
    if exp.get("landmark") is not None and exp.get("landmark") != pred.get("landmark"):
        return False
    return True


def _field_matches(field_name: str, exp: Any, pred: Any) -> bool:
    if field_name == "destination":
        return _destination_matches(exp, pred)
    if field_name in ("must_include", "must_exclude", "waypoints"):
        return sorted(map(str, exp or [])) == sorted(map(str, pred or []))
    if field_name == "children_ages":
        return sorted(exp or []) == sorted(pred or [])
    if field_name == "budget":
        return tuple(exp) == tuple(pred) if exp and pred else exp == pred
    return exp == pred


def validate_prediction(predicted: Mapping[str, Any] | None) -> tuple[bool, list[str]]:
    """Light schema check for one predicted conditions dict."""
    if predicted is None:
        return False, ["predicted is null"]
    problems: list[str] = []
    unknown = [k for k in predicted if k not in FIELDS]
    if unknown:
        problems.append(f"unknown fields: {unknown}")
    for key in ("nights", "rooms", "adults"):
        if predicted.get(key) is not None and not isinstance(predicted[key], int):
            problems.append(f"{key} not int")
    if predicted.get("children_ages") is not None and not isinstance(predicted["children_ages"], list):
        problems.append("children_ages not list")
    for key in ("must_include", "must_exclude", "waypoints"):
        if predicted.get(key) is not None and not isinstance(predicted[key], list):
            problems.append(f"{key} not list")
    dest = predicted.get("destination")
    if dest is not None and not (isinstance(dest, Mapping) and "name" in dest and "place_type" in dest):
        problems.append("destination malformed")
    return (not problems), problems


def _ratio(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def compute_requirement_metrics(run: RunResult) -> dict[str, Any]:
    met = {
        "samples": len(run.samples),
        "status_counts": {},
        "scored_samples": 0,
        "field_true_positive": 0,
        "field_false_positive": 0,
        "field_false_negative": 0,
        "full_match": 0,
        "json_parse_ok": 0,
        "schema_ok": 0,
        "predicted_fields_total": 0,
        "unsupported_fields_total": 0,
        "multi_turn_samples": 0,
        "multi_turn_retained": 0,
        "followup_samples": 0,
        "followup_correct": 0,
        "tool_samples": 0,
        "tool_correct": 0,
        "hard_constraint_samples": 0,
        "hard_constraint_satisfied": 0,
        "per_category": {},
    }
    per_case_scores: list[tuple[int, int, int]] = []
    n_a: dict[str, str] = {}
    for sample in run.samples:
        met["status_counts"][sample.status] = met["status_counts"].get(sample.status, 0) + 1
        if sample.status != STATUS_OK or sample.expected is None or sample.predicted is None:
            continue
        met["scored_samples"] += 1
        exp, pred = sample.expected, sample.predicted
        meta = sample.meta
        ok, _ = validate_prediction(pred)
        met["schema_ok"] += 1 if ok else 0
        met["json_parse_ok"] += 1 if meta.get("parse_ok", True) else 0
        met["unsupported_fields_total"] += len(meta.get("unsupported_fields") or [])

        case_tp = case_fp = case_fn = 0
        for name in FIELDS:
            exp_v = exp.get(name)
            pred_v = pred.get(name)
            if _present(pred_v):
                met["predicted_fields_total"] += 1
            exp_p, pred_p = _present(exp_v), _present(pred_v)
            if exp_p and pred_p:
                if _field_matches(name, exp_v, pred_v):
                    met["field_true_positive"] += 1
                    case_tp += 1
                else:
                    met["field_false_positive"] += 1
                    met["field_false_negative"] += 1
                    case_fp += 1
                    case_fn += 1
            elif exp_p:
                met["field_false_negative"] += 1
                case_fn += 1
            elif pred_p:
                met["field_false_positive"] += 1
                case_fp += 1
        if case_tp + case_fp + case_fn and case_fp == 0 and case_fn == 0:
            met["full_match"] += 1
        if case_tp + case_fp + case_fn:
            per_case_scores.append((case_tp, case_fp, case_fn))

        # per-category tallies for the same TP/FP/FN
        cat = meta.get("primary_category") or "unknown"
        bucket = met["per_category"].setdefault(cat, {"tp": 0, "fp": 0, "fn": 0, "samples": 0})
        bucket["tp"] += case_tp
        bucket["fp"] += case_fp
        bucket["fn"] += case_fn
        bucket["samples"] += 1

        if cat == "multi_turn":
            met["multi_turn_samples"] += 1
            retained = (
                all(item in (pred.get("must_include") or []) for item in (exp.get("must_include") or []))
                and exp.get("nights") == pred.get("nights")
                and exp.get("budget") == pred.get("budget")
            )
            met["multi_turn_retained"] += 1 if retained else 0
        if meta.get("followup_expected"):
            met["followup_samples"] += 1
            met["followup_correct"] += 1 if meta.get("followup_predicted") else 0
        allowed = set(meta.get("tool_calls_allowed") or [])
        called = list(meta.get("tool_calls_predicted") or [])
        if allowed:
            met["tool_samples"] += 1
            met["tool_correct"] += 1 if (set(called) <= allowed) else 0
        expected_hard = (exp.get("must_include") or exp.get("must_exclude") or exp.get("waypoints"))
        if expected_hard:
            met["hard_constraint_samples"] += 1
            hard_ok = (
                sorted(exp.get("must_include") or []) == sorted(pred.get("must_include") or [])
                and sorted(exp.get("must_exclude") or []) == sorted(pred.get("must_exclude") or [])
                and sorted(exp.get("waypoints") or []) == sorted(pred.get("waypoints") or [])
            )
            met["hard_constraint_satisfied"] += 1 if hard_ok else 0

    scored = met["scored_samples"]
    if scored == 0:
        n_a["all_requirement_metrics"] = "no_scored_samples (all not_run/empty/failed)"
    tp, fp, fn = met["field_true_positive"], met["field_false_positive"], met["field_false_negative"]
    micro_p = _ratio(tp, tp + fp)
    micro_r = _ratio(tp, tp + fn)
    micro_f1 = None if (micro_p is None or micro_r is None or (micro_p + micro_r) == 0) else round(
        2 * micro_p * micro_r / (micro_p + micro_r), 4)
    macro_p = macro_r = None
    if per_case_scores:
        p_list = [t / (t + f) for t, f, n in per_case_scores if (t + f) > 0]
        r_list = [t / (t + n) for t, f, n in per_case_scores if (t + n) > 0]
        macro_p = round(sum(p_list) / len(p_list), 4) if p_list else None
        macro_r = round(sum(r_list) / len(r_list), 4) if r_list else None
    metrics = {
        "scoring_version": SCORING_VERSION,
        "definition": "field-level set matching; micro pools all fields, macro averages per-sample P/R",
        "field_exact_match_rate": _ratio(tp, tp + fp + fn),
        "micro_precision": micro_p,
        "micro_recall": micro_r,
        "micro_f1": micro_f1,
        "macro_precision": macro_p,
        "macro_recall": macro_r,
        "full_condition_match_rate": _ratio(met["full_match"], scored),
        "json_parse_rate": _ratio(met["json_parse_ok"], scored),
        "schema_compliance_rate": _ratio(met["schema_ok"], scored),
        "unsupported_field_rate": _ratio(met["unsupported_fields_total"], met["predicted_fields_total"]),
        "multi_turn_retention_rate": _ratio(met["multi_turn_retained"], met["multi_turn_samples"]),
        "followup_handling_rate": _ratio(met["followup_correct"], met["followup_samples"]),
        "tool_constraint_rate": _ratio(met["tool_correct"], met["tool_samples"]),
        "hard_constraint_rate": _ratio(met["hard_constraint_satisfied"], met["hard_constraint_samples"]),
        "counts": met,
        "per_category": met["per_category"],
        "n_a": n_a,
        "denominators": {
            "scored_samples": scored,
            "field_pairs": tp + fp + fn,
            "multi_turn_samples": met["multi_turn_samples"],
        },
    }
    return metrics


def compute_replay_metrics(run: RunResult) -> dict[str, Any]:
    rows = run.samples
    total = len(rows)
    quotes_total = sum(s.meta.get("quotes_total", 0) for s in rows)
    with_score = sum(s.meta.get("quotes_with_score", 0) for s in rows)
    with_reviews = sum(s.meta.get("quotes_with_reviews", 0) for s in rows)
    recall_ok = sum(1 for s in rows if s.meta.get("recall_scoreable"))
    ranking_ok = sum(1 for s in rows if s.meta.get("ranking_scoreable"))
    status_recorded = sum(1 for s in rows if s.meta.get("source_status_recorded"))
    empty_rows = sum(1 for s in rows if s.status == "empty")
    per_source: dict[str, dict[str, int]] = {}
    for s in rows:
        for source, value in (s.meta.get("source_status") or {}).items():
            bucket = per_source.setdefault(source, {"ok": 0, "error": 0, "empty": 0, "skipped": 0})
            text = str(value)
            if text == "ok":
                bucket["ok"] += 1
            elif text.startswith("error") or text == "skipped_circuit":
                bucket["error"] += 1
            elif text == "empty":
                bucket["empty"] += 1
            else:
                bucket["skipped"] += 1
    n_a = {"identity_match_accuracy": "no_independent_entity_label"}
    if ranking_ok == 0:
        n_a["p_at_5"] = "no_independent_relevance_label"
        n_a["ndcg_at_5"] = "no_independent_relevance_label"
    if status_recorded == 0:
        n_a["per_source_return_valid"] = "source_status_missing_in_capture"
    return {
        "scoring_version": SCORING_VERSION,
        "rows": total,
        "empty_rows": empty_rows,
        "recall_coverage": _ratio(recall_ok, total),
        "ranking_scoreable_rows": ranking_ok,
        "quotes_total": quotes_total,
        "quotes_with_score": with_score,
        "quotes_with_reviews": with_reviews,
        "rows_with_source_status": status_recorded,
        "per_source": per_source,
        "n_a": n_a,
        "denominators": {"rows": total, "recall_scoreable": recall_ok},
        "latency_cost": "N/A (not recorded in capture)",
    }


def compute_workflow_metrics(run: RunResult) -> dict[str, Any]:
    rows = run.samples
    terminals: dict[str, int] = {}
    invariant_pass = 0
    invariant_total = 0
    terminal_match = 0
    idem_samples = 0
    idem_correct = 0
    for s in rows:
        terminal = s.meta.get("terminal")
        terminals[terminal] = terminals.get(terminal, 0) + 1
        terminal_match += 1 if s.meta.get("terminal_matches") else 0
        for _name, ok in (s.meta.get("invariants") or {}).items():
            invariant_total += 1
            invariant_pass += 1 if ok else 0
        if s.meta.get("scenario_family") == "idempotency":
            idem_samples += 1
            inv = s.meta.get("invariants") or {}
            idem_correct += 1 if inv.get("same_key_executes_once") and inv.get("second_caller_replayed") else 0
    total = len(rows)
    return {
        "scoring_version": SCORING_VERSION,
        "scenarios": total,
        "terminal_distribution": dict(sorted(terminals.items())),
        "terminal_match_rate": _ratio(terminal_match, total),
        "invariant_pass_rate": _ratio(invariant_pass, invariant_total),
        "idempotency_correctness": _ratio(idem_correct, idem_samples),
        "real_calls": run.real_calls,
        "fake_calls": run.fake_calls,
        "n_a": {
            "latency_p50_p95": "N/A (synthetic in-process, not measured)",
            "token_cost": "N/A (no real model)",
        },
        "denominators": {"scenarios": total, "invariants": invariant_total},
    }


def compute_metrics(run: RunResult) -> dict[str, Any]:
    if run.kind == "requirement":
        return compute_requirement_metrics(run)
    if run.kind == "replay":
        return compute_replay_metrics(run)
    if run.kind == "workflow":
        return compute_workflow_metrics(run)
    raise ValueError(f"unknown run kind {run.kind!r}")


def error_analysis(run: RunResult) -> list[dict[str, Any]]:
    """Return a per-sample failure list with expected / actual / reason."""
    problems: list[dict[str, Any]] = []
    for sample in run.samples:
        if sample.status != STATUS_OK:
            problems.append({
                "case_id": sample.case_id, "reason": sample.status,
                "detail": sample.error, "expected": None, "actual": None,
            })
            continue
        if sample.expected is None or sample.predicted is None:
            continue
        mismatched = []
        for name in FIELDS:
            exp_v, pred_v = sample.expected.get(name), sample.predicted.get(name)
            exp_p, pred_p = _present(exp_v), _present(pred_v)
            if exp_p and pred_p and not _field_matches(name, exp_v, pred_v):
                mismatched.append({"field": name, "expected": exp_v, "actual": pred_v})
            elif exp_p and not pred_p:
                mismatched.append({"field": name, "expected": exp_v, "actual": None})
            elif pred_p and not exp_p:
                mismatched.append({"field": name, "expected": None, "actual": pred_v})
        if mismatched:
            problems.append({
                "case_id": sample.case_id,
                "reason": "field_mismatch",
                "detail": mismatched,
                "expected": sample.expected,
                "actual": sample.predicted,
            })
    return problems
