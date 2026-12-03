"""Offline workflow evaluation harness (S12.28).

Runs the approved pipeline stages over a fixed offline fixture (or a caller
supplied JSONL dataset of captured cases) and reports node-level and
end-to-end metrics. It never contacts a supplier, model or the live database:
interpretation reuses the offline rule parser, ranking reuses the pure
``return_trip`` engine, and recall/quotes/travel inputs come from the fixture.

Real evaluation: pass a JSONL file (one object per line) with keys
``case_id``, ``user_inputs`` and ``expect`` to :func:`evaluate_file`. This is a
*captured* dataset — no network. Live supplier evaluation is intentionally not
performed here and must be separately approved and quota-bound.
"""
from __future__ import annotations

import contextlib
import json
import time
from dataclasses import dataclass
from pathlib import Path

from .. import return_trip as rt
from ..condition_rules import describe_conditions, empty_draft, merge_conditions
from ..contracts import china_today
from ..model_output import ProposalError, parse_proposal
from . import workflow as dev_workflow
from . import policy as dev_policy
from . import reliability as dev_reliability

EVAL_VERSION = "xunqi.eval.v1"

_NODE_IDS = tuple(node["id"] for node in dev_workflow.NODES)

# Narrow deterministic fixture the offline rule parser understands (广州 only).
FIXTURE = (
    {
        "case_id": "city-2n-2r-2a-800",
        "user_inputs": ["广州 明天 住2晚 2间房 每房2成人 无儿童 每房每晚800元"],
        "expect": {"place": "广州", "place_type": "城市", "nights": 2, "rooms": 2,
                   "adults": 2, "children_count": 0, "budget_fen": 80000},
        "sources": {"rollinggo": True, "tuniu": True, "flyai": True},
        "quotes": [
            {"id": "q1", "fen": 80000, "score": 46, "reviews": 320},
            {"id": "q2", "fen": 76000, "score": 44, "reviews": 180},
            {"id": "q3", "fen": 90000, "score": 48, "reviews": 90},
        ],
    },
    {
        "case_id": "city-1n-1r-1a-nobudget",
        "user_inputs": ["广州 后天 住1晚 1间房 每房1成人 无儿童"],
        "expect": {"place": "广州", "place_type": "城市", "nights": 1, "rooms": 1,
                   "adults": 1, "children_count": 0},
        "sources": {"rollinggo": True, "tuniu": False, "flyai": True},
        "quotes": [
            {"id": "q1", "fen": 52000, "score": 45, "reviews": 210},
        ],
    },
    {
        "case_id": "city-3n-2r-2a-degraded-all",
        "user_inputs": ["广州 大后天 住3晚 2间房 每房2成人 无儿童 每房每晚650元"],
        "expect": {"place_type": "城市", "nights": 3, "rooms": 2, "adults": 2,
                   "budget_fen": 65000},
        "sources": {"rollinggo": True, "tuniu": False, "flyai": False},
        "quotes": [
            {"id": "q1", "fen": 65000, "score": 43, "reviews": 75},
        ],
    },
)


@dataclass
class NodeStat:
    node: str
    calls: int = 0
    ok: int = 0
    errors: int = 0
    degraded: int = 0
    total_ms: float = 0.0

    def to_dict(self) -> dict:
        avg = round(self.total_ms / self.calls, 3) if self.calls else 0.0
        return {"node": self.node, "calls": self.calls, "ok": self.ok,
                "errors": self.errors, "degraded": self.degraded, "avg_ms": avg}


@contextlib.contextmanager
def _measure(stat: NodeStat):
    stat.calls += 1
    started = time.perf_counter()
    try:
        yield stat
    except Exception:
        stat.errors += 1
        raise
    else:
        stat.ok += 1
    finally:
        stat.total_ms += (time.perf_counter() - started) * 1000.0


def _interpret(user_inputs, today):
    from ..offline_app import demo_proposal

    text = "\n".join(str(value) for value in user_inputs)
    raw = demo_proposal(text, today)
    proposal = parse_proposal(raw, list(user_inputs))
    return merge_conditions(empty_draft(), proposal, today, user_inputs=list(user_inputs))


def _sources_for(place_type):
    return ["rollinggo", "tuniu", "flyai"] if place_type in ("城市", "景区", "商圈") else ["rollinggo"]


def _evaluate_case(case, today):
    stats = {node_id: NodeStat(node_id) for node_id in _NODE_IDS}
    detail = {"case_id": case.get("case_id")}
    user_inputs = case["user_inputs"]
    draft = {}
    try:
        with _measure(stats["interpret"]):
            draft = _interpret(user_inputs, today)
    except (ProposalError, ValueError) as error:
        detail["interpret_error"] = type(error).__name__

    with _measure(stats["route"]):
        sources = _sources_for(draft.get("place_type"))

    availability = case.get("sources", {})
    status = case.get("source_status") or {}
    with _measure(stats["parallel_recall"]) as stat:
        if status:
            expected_sources = case.get("expected_sources")
            if expected_sources is None:
                expected_sources = [name for name, value in status.items()
                                    if value not in ("skipped_cap", "disabled")]
            expected = [name for name in expected_sources
                        if status.get(name) not in ("skipped_cap", "disabled")]
            contributed = [name for name in expected if status.get(name) == "ok"]
            failed = any(str(status.get(name, "")).startswith("error")
                         or status.get(name) == "skipped_circuit"
                         for name in expected)
        else:
            expected = list(sources)
            contributed = [name for name in expected if availability.get(name, True)]
            failed = len(contributed) < len(expected)
        if failed:
            stat.degraded += 1
    detail["expected_sources"] = list(expected)
    detail["recall_coverage"] = round(len(contributed) / len(expected), 3) if expected else 1.0
    detail["degraded"] = bool(failed)

    with _measure(stats["quotes"]):
        quotes = case.get("quotes") or [{"id": "q1", "fen": 70000, "score": 45, "reviews": 100}]

    with _measure(stats["travel"]):
        _distance_m = case.get("distance_m", 800)

    with _measure(stats["decide"]):
        plans = [
            rt.PlanInput(
                plan_id=quote["id"],
                per_room_night_fen=quote["fen"],
                stay_known_fen=quote["fen"],
                guest_score_tenths=quote.get("score"),
                review_count=quote.get("reviews"),
                upstream_qualified=quote.get("qualified", True),
            )
            for quote in quotes
        ]
        first = rt.rank(plans)
        second = rt.rank(plans)
    detail["decision_deterministic"] = first.order == second.order

    with _measure(stats["guard"]):
        _conditions, missing, _question, _warnings = describe_conditions(draft, today)
    detail["conditions_complete"] = not missing

    expect = case.get("expect", {})
    matched = {key: (draft.get(key) == value) for key, value in expect.items()}
    detail["expect_matched"] = matched
    detail["interpret_ok"] = all(matched.values()) if matched else None
    return detail, stats


def _merge(total: dict, stats: dict) -> None:
    for node_id, stat in stats.items():
        aggregate = total[node_id]
        aggregate.calls += stat.calls
        aggregate.ok += stat.ok
        aggregate.errors += stat.errors
        aggregate.degraded += stat.degraded
        aggregate.total_ms += stat.total_ms


def resilience_probe(policy=None) -> dict:
    """Synthetic fault drill so policy edits have a visible effect.

    Two bounded probes run through :class:`NodeRunner` without touching any
    supplier:

    * ``transient`` — a node fails once then succeeds. With ``retry.attempts`` = 1
      it cannot recover; with >= 2 the retry recovers it (``retries`` counts the
      extra attempts).
    * ``hard_failure`` — a node always fails, so earlier successful nodes are
      recorded as compensations (shows the compensation ledger width).
    """
    effective = dev_policy.merge_policy(policy or {})

    def transient_steps():
        state = {"tries": 0}

        def first(current):
            return current

        def flaky(current):
            state["tries"] += 1
            if state["tries"] <= 1:
                raise RuntimeError("transient")
            return current

        def last(current):
            return current

        return [("parse", first), ("recall", flaky), ("decide", last)]

    def hard_steps():
        def boom(current):
            raise RuntimeError("hard")

        def ok(current):
            return current

        return [("parse", ok), ("route", ok), ("recall", boom)]

    transient = dev_reliability.NodeRunner(effective).run("probe-transient", transient_steps(), state={})
    hard = dev_reliability.NodeRunner(effective).run("probe-hard", hard_steps(), state={})
    return {
        "policy": effective,
        "transient": {
            "ok": transient.ok,
            "attempts": effective["retry"]["attempts"],
            "retries": transient.retries,
            "compensations": len(transient.compensations),
        },
        "hard_failure": {
            "ok": hard.ok,
            "retries": hard.retries,
            "compensations": hard.compensations,
        },
    }


def evaluate(cases=None, today=None, source="offline-fixture", policy=None):
    cases = tuple(FIXTURE if cases is None else cases)
    today = today or china_today()
    effective = dev_policy.merge_policy(policy or {})
    totals = {node_id: NodeStat(node_id) for node_id in _NODE_IDS}
    details = []
    for case in cases:
        detail, stats = _evaluate_case(case, today)
        _merge(totals, stats)
        details.append(detail)

    total = len(details)
    accuracy_fields = [value for d in details for value in d.get("expect_matched", {}).values()]
    accuracy = round(sum(1 for v in accuracy_fields if v) / len(accuracy_fields), 4) if accuracy_fields else 0.0
    recall = round(sum(d["recall_coverage"] for d in details) / total, 4) if total else 0.0
    degraded = round(sum(1 for d in details if d.get("degraded")) / total, 4) if total else 0.0
    deterministic = all(d.get("decision_deterministic", True) for d in details)
    complete = round(sum(1 for d in details if d.get("conditions_complete")) / total, 4) if total else 0.0
    status_counts: dict = {}
    error_counts: dict = {}
    for case in cases:
        for value in (case.get("source_status") or {}).values():
            status_counts[value] = status_counts.get(value, 0) + 1
            if value.startswith("error:"):
                error_counts[value] = error_counts.get(value, 0) + 1
    return {
        "version": EVAL_VERSION,
        "workflow_version": dev_workflow.WORKFLOW_VERSION,
        "source": source,
        "scope": "synthetic offline fixture; not real LLM accuracy and not live inventory",
        "cases": total,
        "policy": effective,
        "resilience": resilience_probe(effective),
        "source_health": {"statuses": status_counts, "errors": error_counts},
        "node_metrics": [totals[node_id].to_dict() for node_id in _NODE_IDS],
        "end_to_end": {
            "interpret_accuracy": accuracy,
            "recall_coverage": recall,
            "degraded_rate": degraded,
            "decision_determinism": deterministic,
            "condition_complete_rate": complete,
        },
        "details": details,
    }


def load_dataset(path):
    """Parse a JSONL captured dataset: {case_id, user_inputs, expect, sources?, quotes?}."""
    cases = []
    text = Path(path).read_text(encoding="utf-8")
    for number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        try:
            record = json.loads(stripped)
        except ValueError as error:
            raise ValueError(f"invalid dataset line {number}: {error}") from error
        if "user_inputs" not in record:
            raise ValueError(f"dataset line {number} missing user_inputs")
        cases.append(record)
    return tuple(cases)


def evaluate_file(path, today=None):
    return evaluate(load_dataset(path), today=today, source=f"dataset:{Path(path).name}")
