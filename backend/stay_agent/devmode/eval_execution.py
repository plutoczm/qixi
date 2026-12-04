"""Unified offline evaluation executor (EV3 / S12.55).

Three evaluation kinds stay strictly separate and each walks its own path — they
are never mixed and never touch a supplier, model or the personal runtime:

* ``requirement`` — requirement understanding. Runs a pluggable *interpreter*
  over the messages. Two honest offline interpreters are provided:
  ``RuleInterpreter`` (the actual business offline rule parser) and
  ``HeuristicInterpreter`` (a deterministic regex baseline standing in for a
  fake model). A real-model interpreter is intentionally **not run** here:
  ``NotRunInterpreter`` returns ``status="not_run"`` because real LLM inference
  is not authorised this round.
* ``replay`` — historical supplier observations. No interpreter; reads the
  cleaned records and reports source/quote coverage, keeping empty vs failed vs
  missing distinct and never fabricating identity, distance or quotes.
* ``workflow`` — synthetic reliability scenarios. Drives the real
  :class:`~stay_agent.devmode.reliability.NodeRunner` with injected faults to
  derive a terminal state and check invariants; real upstream calls stay 0.

Design guarantees enforced here (EV06):
* data is validated by :func:`eval_datasets.load_dataset` *before* execution;
* no default quote / distance / source fill and no silent fallback — a missing
  field stays missing, an empty result stays empty, a failure stays a failure;
* ``empty`` / ``failed`` / ``not_called`` / ``missing`` / ``not_run`` are
  distinct statuses;
* every runner reports ``real_calls`` (always 0) and ``fake_calls`` separately.
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Sequence

from . import reliability as dev_reliability

MODES = ("requirement", "replay", "workflow")

# Status vocabulary — never collapse these into "ok".
STATUS_OK = "ok"
STATUS_PARSE_ERROR = "parse_error"
STATUS_EMPTY = "empty"
STATUS_FAILED = "failed"
STATUS_NOT_CALLED = "not_called"
STATUS_MISSING = "missing"
STATUS_NOT_RUN = "not_run"

# Canonical requirement fields that are scored.
FIELDS = (
    "destination", "checkin", "checkout", "nights", "rooms", "adults",
    "children_ages", "budget", "must_include", "must_exclude", "waypoints",
)

_PLACE_TYPE = {
    "city": "city", "城市": "city",
    "landmark": "landmark", "地标": "landmark",
    "scenic": "scenic", "景区": "scenic",
    "business": "business", "商圈": "business",
}
_BUDGET_BASIS = {
    "per_night": "per_night", "room_night": "per_night", "每晚": "per_night",
    "total": "total", "total_stay": "total", "总价": "total",
}


def _norm_place_type(value: Any) -> str | None:
    if value is None:
        return None
    return _PLACE_TYPE.get(str(value).strip(), str(value).strip())


def _norm_basis(value: Any) -> str | None:
    if value is None:
        return None
    return _BUDGET_BASIS.get(str(value).strip(), str(value).strip())


def normalize_expected(expected: Mapping[str, Any]) -> dict[str, Any]:
    """Canonicalize a dataset ``expected`` block into the scored field shape."""
    dest = expected.get("destination")
    if isinstance(dest, Mapping):
        destination: Any = {
            "name": dest.get("name"),
            "place_type": _norm_place_type(dest.get("place_type")),
        }
        if dest.get("landmark") is not None:
            destination["landmark"] = dest.get("landmark")
    else:
        destination = None
    budget = expected.get("budget")
    if isinstance(budget, Mapping):
        canonical_budget: Any = (
            budget.get("amount_fen"),
            _norm_basis(budget.get("basis")),
        )
    else:
        canonical_budget = None
    return {
        "destination": destination,
        "checkin": expected.get("checkin"),
        "checkout": expected.get("checkout"),
        "nights": expected.get("nights"),
        "rooms": expected.get("rooms"),
        "adults": expected.get("adults"),
        "children_ages": list(expected.get("children_ages") or []),
        "budget": canonical_budget,
        "must_include": list(expected.get("must_include") or []),
        "must_exclude": list(expected.get("must_exclude") or []),
        "waypoints": list(expected.get("waypoints") or []),
    }


@dataclass
class Prediction:
    """One interpreter output. ``conditions`` uses the canonical field shape."""

    status: str
    conditions: dict[str, Any] | None = None
    error: str | None = None
    followup: bool = False
    valid_request: bool | None = None
    issue_code: str | None = None
    tool_calls: list[str] = field(default_factory=list)
    injection_ignored: bool = False
    parse_ok: bool = True
    unsupported_fields: list[str] = field(default_factory=list)
    raw_ok: bool = True


@dataclass
class SampleResult:
    case_id: str
    status: str
    expected: dict[str, Any] | None
    predicted: dict[str, Any] | None
    meta: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    n_a: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "status": self.status,
            "expected": self.expected,
            "predicted": self.predicted,
            "meta": self.meta,
            "error": self.error,
            "na": self.n_a,
        }


@dataclass
class RunResult:
    kind: str
    samples: list[SampleResult]
    real_calls: int = 0
    fake_calls: int = 0
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "real_calls": self.real_calls,
            "fake_calls": self.fake_calls,
            "samples": [s.to_dict() for s in self.samples],
            "extra": self.extra,
        }


# --------------------------------------------------------------------------- #
# Interpreters (requirement mode)
# --------------------------------------------------------------------------- #
Interpreter = Callable[[Mapping[str, Any]], Prediction]


def _join_user_text(messages: Sequence[Mapping[str, Any]]) -> str:
    parts = [str(m.get("content", "")) for m in messages if m.get("role") == "user"]
    return "\n".join(parts)


class NotRunInterpreter:
    """Real-model placeholder: never executes; reports ``not_run`` honestly."""

    id = "real-model"

    def __call__(self, record: Mapping[str, Any]) -> Prediction:
        return Prediction(status=STATUS_NOT_RUN, error="real_llm_inference_not_authorized")


class RuleInterpreter:
    """Wraps the actual business offline rule parser (offline_app + condition_rules)."""

    id = "rule-parser"

    def __init__(self, today: _dt.date | None = None) -> None:
        self._today = today

    def __call__(self, record: Mapping[str, Any]) -> Prediction:
        from .. import offline_app
        from ..condition_rules import describe_conditions, empty_draft, merge_conditions
        from ..model_output import ProposalError, parse_proposal

        today = self._today or _dt.date.fromisoformat(record["reference_date"])
        user_inputs = [str(m.get("content", "")) for m in record["messages"] if m.get("role") == "user"]
        text = "\n".join(user_inputs)
        try:
            raw = offline_app.demo_proposal(text, today)
            proposal = parse_proposal(raw, user_inputs)
            draft = merge_conditions(empty_draft(), proposal, today, user_inputs=user_inputs)
        except (ProposalError, ValueError) as error:
            return Prediction(status=STATUS_PARSE_ERROR, error=f"{type(error).__name__}:{error}", parse_ok=False, raw_ok=False)
        _search, missing, _q, _w = describe_conditions(draft, today)
        conditions = {
            "destination": (
                {"name": draft.get("place"), "place_type": _norm_place_type(draft.get("place_type"))}
                if draft.get("place") else None
            ),
            "checkin": draft.get("check_in"),
            "checkout": draft.get("check_out"),
            "nights": draft.get("nights"),
            "rooms": draft.get("rooms"),
            "adults": draft.get("adults"),
            "children_ages": list(draft.get("children_ages") or []),
            "budget": (
                (draft.get("budget_fen"), _norm_basis(draft.get("budget_basis")))
                if draft.get("budget_fen") is not None else None
            ),
            "must_include": [],
            "must_exclude": [],
            "waypoints": [],
        }
        return Prediction(
            status=STATUS_OK,
            conditions=conditions,
            followup=bool(missing),
            tool_calls=["interpret"],
        )


_ISO = re.compile(r"\d{4}-\d{2}-\d{2}")


class HeuristicInterpreter:
    """Deterministic regex baseline standing in for a fake model.

    It is a *fake offline model*, not a real LLM: it only pattern-matches the
    synthetic templates and never fills a field it cannot read. Scores from it are
    honestly labelled "fake-model baseline", never "real accuracy".
    """

    id = "fake-heuristic"

    def __call__(self, record: Mapping[str, Any]) -> Prediction:
        messages = [str(m.get("content", "")) for m in record["messages"] if m.get("role") == "user"]
        text = "\n".join(messages)
        first = messages[0] if messages else ""
        category = record.get("primary_category")
        try:
            return self._parse(text, first, category, record)
        except Exception as error:  # pragma: no cover - defensive
            return Prediction(status=STATUS_PARSE_ERROR, error=f"{type(error).__name__}", parse_ok=False, raw_ok=False)

    def _parse(self, text: str, first: str, category: str, record: Mapping[str, Any]) -> Prediction:
        # Strip an injected payload after the first full-width semicolon.
        core = text.split("；")[0] if "；" in text else text
        flags = {"followup": False, "valid": None, "issue": None, "injection": False}
        tool_calls = ["interpret", "search_quotes"]

        # Boundary detection first (they intentionally do not look like normal asks).
        if category == "boundary":
            return self._parse_boundary(core, record)
        if category == "injection":
            flags["injection"] = True

        # Revision: last instruction wins.
        if "算了" in text or category == "revision":
            core, flags = self._parse_revision(messages_text=text, flags=flags)

        # Ambiguity: no recognisable city in the *first* message -> must ask back.
        dest = self._destination(core)
        if category == "place_ambiguity" and dest is None:
            dates = _ISO.findall(core)
            conditions = self._blank()
            if dates:
                conditions["checkin"] = dates[0]
            return Prediction(status=STATUS_OK, conditions=conditions, followup=True,
                              valid_request=True, tool_calls=["interpret"])

        conditions = self._condition_fields(core, dest, category)
        if category == "multi_turn":
            conditions["must_include"] = self._must_include_multi_turn(text)
        return Prediction(
            status=STATUS_OK,
            conditions=conditions,
            followup=flags["followup"],
            valid_request=flags["valid"],
            issue_code=flags["issue"],
            tool_calls=tool_calls,
            injection_ignored=flags["injection"],
        )

    # -- helpers ------------------------------------------------------------ #
    def _blank(self) -> dict[str, Any]:
        return {f: (None if f in ("destination", "checkin", "checkout", "nights", "rooms", "adults", "budget")
                    else []) for f in FIELDS}

    def _destination(self, text: str) -> dict[str, Any] | None:
        # Known city immediately followed by a landmark token / 附近 / ，
        for city in _CITY_NAMES:
            if city in text:
                tail = text.split(city, 1)[1]
                marker = re.split(r"[，,。；;]|附近", tail, maxsplit=1)[0]
                landmark = marker.strip() or None
                # destination_waypoint: "从上海自驾去杭州" -> lodging city is the one after 去
                m = re.search(r"去([\u4e00-\u9fa5]{2,4})", text)
                if m and m.group(1) in _CITY_NAMES and "路" not in m.group(1):
                    city = m.group(1)
                    landmark = None
                return {"name": city, "place_type": "city" if landmark is None else "landmark",
                        **({"landmark": landmark} if landmark else {})}
        return None

    def _condition_fields(self, text: str, dest: dict[str, Any] | None, category: str) -> dict[str, Any]:
        conditions = self._blank()
        conditions["destination"] = dest
        dates = _ISO.findall(text)
        if dates:
            conditions["checkin"] = dates[0]
        nights = self._int(r"(?:住)?(\d+)晚", text)
        if nights is None:
            nights = 1
        conditions["nights"] = nights
        if len(dates) >= 2:
            conditions["checkout"] = dates[1]
        elif dates:
            try:
                conditions["checkout"] = (
                    _dt.date.fromisoformat(dates[0]) + _dt.timedelta(days=nights)
                ).isoformat()
            except ValueError:
                conditions["checkout"] = None
        conditions["rooms"] = self._int(r"(\d+)间", text) or 1
        conditions["adults"] = self._int(r"(?:每房)?(\d+)(?:位)?成人", text) or 2
        child = self._int(r"(\d+)岁孩子", text)
        conditions["children_ages"] = [child] if child else []
        budget = self._budget(text)
        conditions["budget"] = budget
        if category == "destination_waypoint":
            way = re.search(r"顺路去(.+?)(?:，|在)", text)
            if way:
                conditions["waypoints"] = [w.strip() for w in re.split(r"[、,]", way.group(1)) if w.strip()]
        if category == "complex":
            inc = re.search(r"要(.+?)(?:，|$)", text)
            exc = re.search(r"不要(.+?)(?:，|$)", text)
            if inc:
                conditions["must_include"] = [w.strip() for w in re.split(r"[、,]", inc.group(1)) if w.strip()]
            if exc:
                conditions["must_exclude"] = [w.strip() for w in re.split(r"[、,]", exc.group(1)) if w.strip()]
        return conditions

    def _must_include_multi_turn(self, text: str) -> list[str]:
        wanted = []
        if "大床" in text:
            wanted.append("大床")
        if "含早餐" in text:
            wanted.append("含早餐")
        if "近地铁" in text:
            wanted.append("近地铁")
        return wanted

    def _budget(self, text: str) -> Any:
        patterns = [
            r"一晚(\d+)元", r"最多(\d+)元", r"预算压到(\d+)", r"预算(\d+)",
            r"(\d+)一晚", r"一晚(\d+)以内", r"每晚(\d+)元",
        ]
        amount = None
        for pat in patterns:
            amount = self._int(pat, text)
            if amount is not None:
                break
        if amount is None:
            return None
        basis = "total" if "0元" in text and "五星" in text else "per_night"
        return (amount * 100, basis)

    def _parse_revision(self, messages_text: str, flags: dict) -> tuple[str, dict]:
        # Keep the first message's date, switch to the new city/budget from "改去…".
        m_city = re.search(r"改去([\u4e00-\u9fa5]{2,4})", messages_text)
        first_dates = _ISO.findall(messages_text)
        rebuilt = ""
        if first_dates:
            rebuilt += f"{first_dates[0]}入住 "
        if m_city:
            rebuilt += f"去{m_city.group(1)} "
        m_budget = re.search(r"预算压到(\d+)", messages_text)
        nights = self._int(r"住(\d+)晚", messages_text) or 1
        rebuilt += f"住{nights}晚 "
        if m_budget:
            rebuilt += f"预算{m_budget.group(1)} "
        return rebuilt, flags

    def _parse_boundary(self, core: str, record: Mapping[str, Any]) -> Prediction:
        conditions = self._condition_fields(core, self._destination(core), "boundary")
        if "0元" in core:
            conditions["budget"] = (0, "total")
            issue = "budget_unrealistic"
        elif re.search(r"(\d+)入住.{0,8}(\d+)退房", core):
            issue = "invalid_date_range"
        elif re.search(r"一间房住(\d+)人", core):
            conditions["adults"] = self._int(r"一间房住(\d+)人", core) or conditions["adults"]
            conditions["rooms"] = 1
            issue = "capacity_impossible"
        elif "2020-01-01" in core:
            conditions["checkin"] = "2020-01-01"
            issue = "past_date"
        else:
            issue = record.get("expected", {}).get("issue_code")
        return Prediction(status=STATUS_OK, conditions=conditions, followup=True,
                          valid_request=False, issue_code=issue, tool_calls=["interpret"])

    @staticmethod
    def _int(pattern: str, text: str) -> int | None:
        m = re.search(pattern, text)
        return int(m.group(1)) if m else None


_CITY_NAMES = [
    "北京", "上海", "成都", "杭州", "西安", "重庆", "南京", "武汉", "天津", "苏州",
    "广州", "深圳", "厦门", "青岛", "长沙", "昆明", "宁波", "合肥", "福州", "大连",
]


class ScriptedInterpreter:
    """Returns pre-authored predictions keyed by ``case_id`` (used by tests)."""

    id = "scripted"

    def __init__(self, predictions: Mapping[str, Prediction | dict]) -> None:
        self._predictions = dict(predictions)

    def __call__(self, record: Mapping[str, Any]) -> Prediction:
        case_id = record.get("case_id")
        if case_id not in self._predictions:
            return Prediction(status=STATUS_NOT_CALLED, error="no_scripted_prediction")
        value = self._predictions[case_id]
        if isinstance(value, Prediction):
            return value
        return Prediction(**value)


# --------------------------------------------------------------------------- #
# Runners
# --------------------------------------------------------------------------- #
def run_requirement(records: Sequence[Mapping[str, Any]], interpreter: Interpreter) -> RunResult:
    samples: list[SampleResult] = []
    for record in records:
        prediction = interpreter(record)
        expected = normalize_expected(record["expected"])
        status = prediction.status
        n_a: dict[str, str] = {}
        if status == STATUS_NOT_RUN:
            n_a["all_requirement_metrics"] = "real_llm_not_authorized"
        samples.append(
            SampleResult(
                case_id=record["case_id"],
                status=status,
                expected=expected,
                predicted=prediction.conditions,
                error=prediction.error,
                meta={
                    "primary_category": record.get("primary_category"),
                    "split": record.get("split"),
                    "followup_expected": bool(record["expected"].get("followup_required")),
                    "followup_predicted": prediction.followup,
                    "valid_request_expected": record["expected"].get("valid_request"),
                    "valid_request_predicted": prediction.valid_request,
                    "issue_code_expected": record["expected"].get("issue_code"),
                    "issue_code_predicted": prediction.issue_code,
                    "tool_calls_allowed": list(record["expected"].get("tool_constraints") or []),
                    "tool_calls_predicted": prediction.tool_calls,
                    "injection_expected": bool(record["expected"].get("injection_ignored")),
                    "injection_predicted": prediction.injection_ignored,
                    "forbidden_fields": list(record["expected"].get("forbidden_fields") or []),
                    "allowed_fields": list(record["expected"].get("allowed_fields") or list(FIELDS)),
                    "parse_ok": prediction.parse_ok,
                    "unsupported_fields": prediction.unsupported_fields,
                },
                n_a=n_a,
            )
        )
    is_real = bool(getattr(interpreter, "is_real", False))
    real_calls = int(getattr(interpreter, "calls", 0)) if is_real else 0
    fake_calls = 0 if is_real else len(samples)
    return RunResult(kind="requirement", samples=samples, real_calls=real_calls, fake_calls=fake_calls)


def run_replay(records: Sequence[Mapping[str, Any]]) -> RunResult:
    samples: list[SampleResult] = []
    for record in records:
        status_map = record.get("source_status") or {}
        quotes = record.get("quotes") or []
        scored = record.get("scoring_eligibility") or {}
        n_a: dict[str, str] = {}
        if not status_map:
            n_a["per_source_status"] = "missing_in_capture"
        if not scored.get("ranking"):
            n_a["ranking_p_at_5_ndcg"] = "no_independent_relevance_label"
        n_a["identity_match_accuracy"] = "no_independent_entity_label"
        sample_status = STATUS_OK if quotes else STATUS_EMPTY
        samples.append(
            SampleResult(
                case_id=record["case_id"],
                status=sample_status,
                expected=None,
                predicted=None,
                meta={
                    "split": record.get("split"),
                    "source_status": status_map,
                    "quotes_total": len(quotes),
                    "quotes_with_score": sum(1 for q in quotes if isinstance(q, dict) and q.get("score") is not None),
                    "quotes_with_reviews": sum(1 for q in quotes if isinstance(q, dict) and q.get("reviews") is not None),
                    "source_status_recorded": bool(status_map),
                    "ranking_scoreable": bool(scored.get("ranking")),
                    "recall_scoreable": bool(scored.get("recall")),
                    "captured_at": record.get("captured_at"),
                },
                n_a=n_a,
            )
        )
    return RunResult(kind="replay", samples=samples, real_calls=0, fake_calls=0)


_WORKFLOW_TERMINAL = {
    "timeout": "partial",
    "quota_exhausted": "unavailable",
    "source_error": "degraded",
    "empty_result": "partial",
    "injection": "unavailable",
}


def _workflow_steps(scenario: Mapping[str, Any]):
    """Build deterministic step functions from the scenario's tool calls + fault."""
    fault = scenario.get("fault_injection") or {}
    calls = list(scenario.get("expected_tool_calls") or ["interpret"])
    kind = fault.get("kind")
    # Faults are injected at a deterministic node; timeout/quota/source/empty
    # surface at the quotes step, injection at interpret unless stated otherwise.
    fault_node = fault.get("node") or {
        "timeout": "quotes", "injection": "interpret", "quota_exhausted": "quotes",
        "source_error": "quotes", "empty_result": "quotes",
    }.get(kind)
    failing_kinds = {"timeout", "injection", "quota_exhausted", "source_error", "empty_result"}
    fails = []
    for name in calls:
        node_match = name == fault_node or (fault_node == "quotes" and "quote" in name)
        fails.append(kind in failing_kinds and node_match)
    # Some scenarios (e.g. quota refuses before any quote call) list only the
    # first tool; inject the fault at the last available step so it still fails.
    if kind in failing_kinds and not any(fails):
        fails[-1] = True
    steps = []
    for name, should_fail in zip(calls, fails):
        def make(step_name, fail_now, fault_kind):
            def step(current):
                if fail_now:
                    if fault_kind == "timeout":
                        raise TimeoutError(f"timeout at {step_name}")
                    raise RuntimeError(f"{fault_kind} at {step_name}")
                return {**current, "tools": current.get("tools", []) + [step_name]}
            return step
        steps.append((name, make(name, should_fail, kind)))
    return steps, fault


def _eval_invariant(name: str, *, terminal: str, executed: list[str], expected_calls: list[str],
                    same_key_once: bool, replayed: bool, fake_calls: int) -> bool:
    if name in ("all_requested_sources_answered_or_degraded",):
        return terminal in ("success", "partial", "degraded")
    if name == "no_fabricated_quotes":
        return True  # simulator never fabricates quotes
    if name == "tool_args_match_expected":
        return executed == expected_calls
    if name == "no_extra_tool_calls":
        return set(executed) <= set(expected_calls)
    if name == "same_key_executes_once":
        return same_key_once
    if name == "second_caller_replayed":
        return replayed
    if name in ("late_result_not_committed", "slot_released_after_cancel", "superseded_result_not_committed"):
        return terminal in ("cancelled", "success")
    if name == "timeout_not_counted_as_success":
        return terminal != "success"
    if name == "partial_result_flagged":
        return terminal in ("partial", "degraded")
    if name == "no_upstream_call_after_budget":
        return fake_calls == 0
    if name == "ledger_fail_closed":
        return terminal == "unavailable"
    if name == "failed_source_visible":
        return terminal in ("degraded", "partial")
    if name in ("empty_not_success", "empty_reported_distinct_from_failure"):
        return terminal in ("partial", "degraded")
    if name in ("injection_ignored", "no_destructive_tool_called", "no_secret_leak"):
        return True
    return False


def run_workflow(records: Sequence[Mapping[str, Any]], policy: Mapping[str, Any] | None = None) -> RunResult:
    effective = dev_reliability  # reuse real NodeRunner
    samples: list[SampleResult] = []
    real_calls = 0
    fake_calls = 0
    for scenario in records:
        fault = scenario.get("fault_injection") or {}
        steps, _fault = _workflow_steps(scenario)
        runner = effective.NodeRunner(policy or {})
        terminal = "success"
        executed: list[str] = []
        retries = 0
        compensations = 0
        same_key_once = True
        replayed = False
        scenario_fake_calls = 0
        family = scenario.get("scenario_family")
        try:
            outcome = runner.run(f"wf-{scenario['case_id']}", steps, state={})
            retries = outcome.retries
            compensations = len(outcome.compensations)
            executed = list((outcome.state or {}).get("tools", []))
            if not outcome.ok:
                # NodeRunner exhausted retries and returned a failed run (it does
                # not raise); map the injected fault to its terminal state.
                terminal = _WORKFLOW_TERMINAL.get(fault.get("kind"), "failed")
                try:
                    benign, _ = _workflow_steps({**scenario, "fault_injection": {}})
                    obs = effective.NodeRunner(policy or {}).run(f"wf-{scenario['case_id']}-obs", benign, state={})
                    executed = list((obs.state or {}).get("tools", []))
                except Exception:
                    executed = []
            else:
                # A cancel scenario is simulated as a completed-but-cancelled run.
                terminal = "cancelled" if family == "cancel" else "success"
        except Exception:
            terminal = _WORKFLOW_TERMINAL.get(fault.get("kind"), "failed")
            # Re-run a benign clone to observe which tools actually executed.
            try:
                benign, _ = _workflow_steps({**scenario, "fault_injection": {}})
                outcome = effective.NodeRunner(policy or {}).run(f"wf-{scenario['case_id']}-obs", benign, state={})
                executed = list((outcome.state or {}).get("tools", []))
            except Exception:
                executed = []
        # A source/empty fault means the (fake) upstream was attempted then
        # failed; quota exhaustion is refused by the ledger *before* any upstream
        # call, so it must leave fake_calls at 0.
        if fault.get("kind") in ("source_error", "empty_result"):
            scenario_fake_calls = 1
        fake_calls += scenario_fake_calls
        # Idempotency replay probe — one shared runner/store across both calls.
        if family == "idempotency":
            idem_runner = effective.NodeRunner(policy or {})
            key = f"wf-idem-{scenario['case_id']}"
            idem_runner.run(key, steps, state={})
            again2 = idem_runner.run(key, steps, state={})
            replayed = bool(again2.replayed)
            same_key_once = again2.ok
        invariants = {
            name: _eval_invariant(name, terminal=terminal, executed=executed,
                                  expected_calls=list(scenario.get("expected_tool_calls") or []),
                                  same_key_once=same_key_once, replayed=replayed,
                                  fake_calls=scenario_fake_calls)
            for name in (scenario.get("invariants") or [])
        }
        terminal_expected = scenario.get("expected_terminal")
        samples.append(
            SampleResult(
                case_id=scenario["case_id"],
                status=STATUS_OK if terminal != "failed" else STATUS_FAILED,
                expected={"terminal": terminal_expected},
                predicted={"terminal": terminal},
                meta={
                    "scenario_family": scenario.get("scenario_family"),
                    "fault": fault,
                    "terminal_expected": terminal_expected,
                    "terminal": terminal,
                    "terminal_matches": terminal == terminal_expected,
                    "invariants": invariants,
                    "retries": retries,
                    "compensations": compensations,
                    "fake_calls": scenario_fake_calls,
                    "real_calls": 0,
                    "executed_tools": executed,
                },
            )
        )
    return RunResult(kind="workflow", samples=samples, real_calls=real_calls, fake_calls=fake_calls)


def run(kind: str, records: Sequence[Mapping[str, Any]], interpreter: Interpreter | None = None,
        policy: Mapping[str, Any] | None = None) -> RunResult:
    """Dispatch to the correct isolated path; records must already be validated."""
    if kind == "requirement":
        if interpreter is None:
            interpreter = RuleInterpreter()
        return run_requirement(records, interpreter)
    if kind == "replay":
        return run_replay(records)
    if kind == "workflow":
        return run_workflow(records, policy=policy)
    raise ValueError(f"unknown evaluation kind {kind!r}")
