"""Run configuration, versioned reports and version comparison (EV3 / S12.57).

A *report* is a reproducible, sanitised snapshot: fixed dataset version / split,
reference clock, sample order, interpreter (rule/fake-model), policy digest and
scoring version, plus aggregate metrics, per-sample results, per-sample error
analysis and the real/fake call counts. Two reports may be compared only when
they share the same dataset kind/version/split, reference clock, scoring version
and sample order; otherwise :func:`compare_reports` refuses with an explicit
``INCOMPARABLE`` reason instead of inventing a delta.

Reports never contain provider raw responses or user real inputs; the runner only
reads the versioned offline datasets. Nothing here contacts a network.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

from . import eval_metrics
from .eval_execution import RunResult

REPORT_VERSION = "xunqi.eval.report.v1"
GEN_VERSION = "ev3.v1"
COMPARE_KEYS = ("dataset_kind", "dataset_version", "split", "reference_date",
                "scoring_version", "sample_order")


class IncomparableError(ValueError):
    def __init__(self, reason: str) -> None:
        super().__init__(f"INCOMPARABLE: {reason}")
        self.reason = reason


def policy_digest(policy: Mapping[str, Any] | None) -> str:
    if not policy:
        return "default"
    payload = json.dumps(policy, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return "sha256:" + hashlib.sha256(payload).hexdigest()[:16]


@dataclass(frozen=True)
class RunConfig:
    dataset_kind: str
    dataset_version: str
    split: str | None
    mode: str
    interpreter_id: str
    reference_date: str
    scoring_version: str = eval_metrics.SCORING_VERSION
    policy_digest: str = "default"
    generator_version: str = GEN_VERSION
    sample_order: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "dataset_kind": self.dataset_kind,
            "dataset_version": self.dataset_version,
            "split": self.split,
            "mode": self.mode,
            "interpreter_id": self.interpreter_id,
            "reference_date": self.reference_date,
            "scoring_version": self.scoring_version,
            "policy_digest": self.policy_digest,
            "generator_version": self.generator_version,
            "sample_order": list(self.sample_order),
        }


def build_report(*, config: RunConfig, run: RunResult, metrics: Mapping[str, Any],
                 errors: Sequence[Mapping[str, Any]], dataset_summary: Mapping[str, Any],
                 limitations: Sequence[str] | None = None) -> dict[str, Any]:
    return {
        "report_version": REPORT_VERSION,
        "generated_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        "config": config.to_dict(),
        "dataset_summary": dict(dataset_summary),
        "metrics": dict(metrics),
        "real_calls": run.real_calls,
        "fake_calls": run.fake_calls,
        "sample_results": [s.to_dict() for s in run.samples],
        "errors": list(errors),
        "limitations": list(limitations or []),
        "sanitised": True,
    }


def save_report(report: Mapping[str, Any], path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    return target


def load_report(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _metric_leaves(metrics: Mapping[str, Any]) -> dict[str, float]:
    out: dict[str, float] = {}
    for key, value in metrics.items():
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            out[key] = float(value)
    return out


def compare_reports(a: Mapping[str, Any], b: Mapping[str, Any]) -> dict[str, Any]:
    """Compare two reports of the *same condition*; raise if not comparable."""
    ca, cb = a.get("config", {}), b.get("config", {})
    for key in COMPARE_KEYS:
        va, vb = ca.get(key), cb.get(key)
        if key == "sample_order":
            va, vb = tuple(va or []), tuple(vb or [])
        if va != vb:
            raise IncomparableError(f"config '{key}' differs: {va!r} != {vb!r}")
    samples_a = {s["case_id"]: s for s in a.get("sample_results", [])}
    samples_b = {s["case_id"]: s for s in b.get("sample_results", [])}
    if set(samples_a) != set(samples_b):
        raise IncomparableError("case set differs between reports")
    ma, mb = _metric_leaves(a.get("metrics", {})), _metric_leaves(b.get("metrics", {}))
    deltas = {}
    for key in sorted(set(ma) & set(mb)):
        deltas[key] = {"before": ma[key], "after": mb[key], "delta": round(mb[key] - ma[key], 4)}
    changed = []
    for case_id in ca.get("sample_order") or sorted(samples_a):
        sa, sb = samples_a[case_id], samples_b[case_id]
        if sa.get("predicted") != sb.get("predicted") or sa.get("status") != sb.get("status"):
            changed.append({
                "case_id": case_id,
                "status_before": sa.get("status"),
                "status_after": sb.get("status"),
                "predicted_before": sa.get("predicted"),
                "predicted_after": sb.get("predicted"),
            })
    return {
        "comparable": True,
        "variant_a": {"interpreter_id": ca.get("interpreter_id"), "policy_digest": ca.get("policy_digest")},
        "variant_b": {"interpreter_id": cb.get("interpreter_id"), "policy_digest": cb.get("policy_digest")},
        "metric_deltas": deltas,
        "changed_samples": changed,
        "n_changed": len(changed),
    }
