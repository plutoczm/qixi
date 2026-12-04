"""Human-review pipeline for the offline evaluation datasets.

The materialised evaluation datasets carry ``review_status="provisional"``
because they were machine-generated as a starting point.  This module turns
those provisional rows into a reviewable queue and applies explicit human
decisions to produce *gold* rows.  Nothing here guesses a decision: a row only
becomes ``human_reviewed`` when a concrete accepted/modified decision names a
reviewer.  Rejected rows are retained (never silently dropped) and excluded
from the gold set.

Only dataset JSONL files under an allowed root are touched; the original
collected/committed files are never mutated in place.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from . import eval_datasets as ds

REVIEW_VERSION = "xunqi.eval.review.v1"
DECISIONS = ("accept", "modify", "reject")
# Decision -> resulting review_status.  ``pending`` rows keep ``provisional``.
_STATUS_BY_DECISION = {
    "accept": "human_reviewed",
    "modify": "human_reviewed",
    "reject": "rejected",
}


class ReviewError(Exception):
    """Raised for structurally invalid review input."""

    def __init__(self, code: str, message: str = "") -> None:
        self.code = code
        self.message = message or code
        super().__init__(f"{code}:{message}" if message else code)


def _require_str(value: Any, field: str, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str) or (not allow_empty and not value.strip()):
        raise ReviewError("MISSING_FIELD", field)
    return value


def build_queue(
    records: Sequence[Mapping[str, Any]],
    *,
    kind: str = "requirement",
) -> list[dict[str, Any]]:
    """Return a review queue: one entry per record, decision still pending."""

    queue: list[dict[str, Any]] = []
    for record in records:
        queue.append(
            {
                "review_version": REVIEW_VERSION,
                "case_id": record.get("case_id"),
                "kind": kind,
                "split": record.get("split"),
                "scenario_family": record.get("scenario_family"),
                "primary_category": record.get("primary_category"),
                "dataset_version": record.get("dataset_version"),
                "current_status": record.get("review_status", "provisional"),
                "messages": record.get("messages"),
                "expected_snapshot": copy.deepcopy(record.get("expected")),
                "checks": [
                    "destination_and_dates_correct",
                    "occupancy_and_budget_correct",
                    "constraints_reflect_request",
                    "no_invented_fields",
                ],
                "decision": "pending",
                "reviewer": "",
                "reviewed_at": "",
                "reason": "",
                "expected_patch": None,
            }
        )
    return queue


def load_decisions(path: str | Path) -> list[dict[str, Any]]:
    """Load a decisions file (JSONL or a JSON list)."""

    text = Path(path).read_text(encoding="utf-8")
    stripped = text.strip()
    if not stripped:
        return []
    if stripped.startswith("["):
        data = json.loads(stripped)
        if not isinstance(data, list):
            raise ReviewError("INVALID_DECISIONS", "expected a JSON list")
        return data
    decisions: list[dict[str, Any]] = []
    for line in stripped.splitlines():
        line = line.strip()
        if line:
            decisions.append(json.loads(line))
    return decisions


def _validate_decision(decision: Mapping[str, Any]) -> None:
    _require_str(decision.get("case_id"), "case_id")
    choice = decision.get("decision")
    if choice not in DECISIONS:
        raise ReviewError("INVALID_DECISION", str(choice))
    _require_str(decision.get("reviewer"), "reviewer")
    _require_str(decision.get("reviewed_at"), "reviewed_at")
    if choice == "modify":
        patch = decision.get("expected_patch")
        if not isinstance(patch, Mapping):
            raise ReviewError("MISSING_FIELD", "expected_patch required for modify")


def apply_decisions(
    records: Sequence[Mapping[str, Any]],
    decisions: Iterable[Mapping[str, Any]],
    *,
    annotation_basis_extra: str = "human-reviewed",
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Return (new_records, summary).

    ``records`` is not mutated.  Every decision is validated; a decision that
    names an unknown case or an illegal choice fails the whole application so a
    partial, half-reviewed dataset can never be written.
    """

    decisions = list(decisions)
    by_case: dict[str, Mapping[str, Any]] = {}
    for decision in decisions:
        _validate_decision(decision)
        case_id = decision["case_id"]
        if case_id in by_case:
            raise ReviewError("DUPLICATE_DECISION", case_id)
        by_case[case_id] = decision

    known = {str(r.get("case_id")) for r in records}
    unknown = [cid for cid in by_case if cid not in known]
    if unknown:
        raise ReviewError("UNKNOWN_CASE_ID", ",".join(sorted(unknown)))

    out: list[dict[str, Any]] = []
    counts = {"pending": 0, "accept": 0, "modify": 0, "reject": 0}
    for record in records:
        new = copy.deepcopy(dict(record))
        decision = by_case.get(str(record.get("case_id")))
        if decision is None:
            counts["pending"] += 1
            out.append(new)
            continue
        choice = decision["decision"]
        counts[choice] += 1
        new["review_status"] = _STATUS_BY_DECISION[choice]
        new["reviewed_by"] = decision["reviewer"]
        new["reviewed_at"] = decision["reviewed_at"]
        new["review_reason"] = str(decision.get("reason", ""))
        basis = str(new.get("annotation_basis", "")).strip()
        tag = f"{annotation_basis_extra}:{choice}"
        new["annotation_basis"] = f"{basis}; {tag}" if basis else tag
        if choice == "modify":
            merged = copy.deepcopy(dict(new.get("expected") or {}))
            merged.update(copy.deepcopy(dict(decision["expected_patch"])))
            new["expected"] = merged
        out.append(new)

    statuses = [r.get("review_status") for r in out]
    summary = {
        "review_version": REVIEW_VERSION,
        "total": len(out),
        "pending": counts["pending"],
        "accepted": counts["accept"],
        "modified": counts["modify"],
        "rejected": counts["reject"],
        "gold": sum(1 for s in statuses if s == "human_reviewed"),
        "rejected_out": counts["reject"],
    }
    return out, summary


def write_records(path: str | Path, records: Sequence[Mapping[str, Any]]) -> None:
    """Atomically write JSONL (UTF-8, one object per line)."""

    lines = [json.dumps(record, ensure_ascii=False) for record in records]
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tmp.replace(target)


def read_records(path: str | Path) -> list[dict[str, Any]]:
    text = Path(path).read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]
