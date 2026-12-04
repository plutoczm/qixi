"""Authorized real-LLM interpreter for requirement evaluation (EV5/C).

This is the *real* model path.  It is deliberately hard to enable:

* it refuses to construct unless ``XUNQI_EVAL_REAL_MODEL_AUTHORIZED=1``;
* every call consumes one bounded ``reserve_http("model")`` slot (the adapter
  enforces that) and the interpreter additionally caps itself at ``max_calls``;
* a missing key, timeout, bad JSON or a disabled provider yields an explicit
  ``failed``/``parse_error``/``not_run`` status -- it never silently falls back
  to a rule/fake result.

The model is asked to emit only the canonical condition JSON.  Predictions are
built with the same canonical shape as ``RuleInterpreter`` so the existing
metrics apply unchanged.
"""

from __future__ import annotations

import json
import os
import threading
import time
from typing import Any, Mapping

from . import eval_execution as ex

AUTH_ENV = "XUNQI_EVAL_REAL_MODEL_AUTHORIZED"
BUDGET_ENV = "XUNQI_EVAL_REAL_MODEL_MAX_CALLS"
DEFAULT_MODEL = "deepseek-flash"

_SYSTEM = (
    "你是酒店住宿查询的条件解析器。请从用户输入中尽可能完整地抽取条件，只输出一个 JSON 对象，"
    "严格使用给定字段名，不要输出解释、注释或代码块围栏。未提及的字段用 null 或 []。"
    "日期用 YYYY-MM-DD；budget_amount_yuan 用元为单位的整数；budget_basis 取 per_night 或 total；"
    "destination_place_type 取 city/district/landmark/scenic，destination_name 填城市名，"
    "destination_landmark 填具体商圈/地标（如三里屯、陆家嘴）。"
    "示例：输入『北京三里屯附近，2026-12-17入住1晚，一晚400元以内的酒店』输出 "
    '{"destination_name":"北京","destination_place_type":"landmark","destination_landmark":"三里屯",'
    '"checkin":"2026-12-17","checkout":"2026-12-18","nights":1,"rooms":null,"adults":null,"children_ages":[],'
    '"budget_amount_yuan":400,"budget_basis":"per_night","must_include":[],"must_exclude":[],"waypoints":[]}'
)

_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "destination_name": {"type": ["string", "null"]},
        "destination_place_type": {"type": ["string", "null"]},
        "destination_landmark": {"type": ["string", "null"]},
        "checkin": {"type": ["string", "null"]},
        "checkout": {"type": ["string", "null"]},
        "nights": {"type": ["integer", "null"]},
        "rooms": {"type": ["integer", "null"]},
        "adults": {"type": ["integer", "null"]},
        "children_ages": {"type": "array", "items": {"type": "integer"}},
        "budget_amount_yuan": {"type": ["integer", "number", "null"]},
        "budget_basis": {"type": ["string", "null"]},
        "must_include": {"type": "array", "items": {"type": "string"}},
        "must_exclude": {"type": "array", "items": {"type": "string"}},
        "waypoints": {"type": "array", "items": {"type": "string"}},
    },
}


class RealModelNotAuthorized(RuntimeError):
    pass


class RealModelInterpreter:
    """One real-model call per record, hard-capped by ``max_calls``."""

    id = "real-model-deepseek"
    is_real = True

    def __init__(self, *, max_calls: int, model: str = DEFAULT_MODEL, router=None) -> None:
        if os.environ.get(AUTH_ENV) != "1":
            raise RealModelNotAuthorized(
                f"set {AUTH_ENV}=1 to enable real-model evaluation"
            )
        if int(max_calls) <= 0:
            raise RealModelNotAuthorized("max_calls must be positive and explicit")
        self.max_calls = int(max_calls)
        self.calls = 0
        self.model = model
        self._router = router
        self._route = None
        self._cancelled = threading.Event()
        self.usage: dict[str, int] = {}
        # Real runs pace themselves to stay under the model ledger's per-minute
        # cap; injected-router tests set a zero pace so they stay fast.
        self._pace = 0.0 if router is not None else float(os.environ.get("XUNQI_EVAL_REAL_MODEL_PACE_S", "10.5"))
        self._last_call = 0.0

    def _get_router(self):
        if self._router is None:
            from ..providers.llm.adapters import ModelRouter

            self._router = ModelRouter()
        if self._route is None:
            self._route = self._router.resolve("deepseek")
        return self._router

    def __call__(self, record: Mapping[str, Any]) -> "ex.Prediction":
        if self.calls >= self.max_calls:
            return ex.Prediction(status=ex.STATUS_NOT_RUN, error="real_model_budget_exhausted")

        user_inputs = [str(m.get("content", "")) for m in record.get("messages", []) if m.get("role") == "user"]
        prompt = "\n".join(user_inputs)
        if self._pace > 0 and self._last_call:
            wait = self._pace - (time.monotonic() - self._last_call)
            if wait > 0:
                time.sleep(wait)
        self.calls += 1
        self._last_call = time.monotonic()
        try:
            router = self._get_router()
            result = router.generate(
                self._route,
                _SYSTEM,
                prompt,
                _SCHEMA,
                self._cancelled,
                deadline=time.monotonic() + 90,
            )
        except Exception as error:  # adapter/bridge errors are explicit failures
            return ex.Prediction(
                status=ex.STATUS_FAILED,
                error=f"{type(error).__name__}:{getattr(error, 'code', error)}",
                parse_ok=False,
                raw_ok=False,
            )

        for key, value in (getattr(result, "usage", None) or {}).items():
            if isinstance(value, int):
                self.usage[key] = self.usage.get(key, 0) + value

        try:
            parsed = json.loads(result.text)
        except (ValueError, TypeError):
            return ex.Prediction(status=ex.STATUS_PARSE_ERROR, error="model_json_parse_error", parse_ok=False, raw_ok=False)
        if not isinstance(parsed, Mapping):
            return ex.Prediction(status=ex.STATUS_PARSE_ERROR, error="model_json_not_object", parse_ok=False, raw_ok=False)

        conditions = _to_conditions(parsed)
        return ex.Prediction(status=ex.STATUS_OK, conditions=conditions, tool_calls=["interpret"])


def _to_conditions(parsed: Mapping[str, Any]) -> dict[str, Any]:
    """Map the flat model JSON into the canonical condition shape."""

    def _int(value: Any) -> int | None:
        if isinstance(value, bool) or value is None:
            return None
        if isinstance(value, (int, float)):
            return int(value)
        return None

    name = parsed.get("destination_name")
    destination = None
    if isinstance(name, str) and name.strip():
        destination = {"name": name.strip(), "place_type": parsed.get("destination_place_type")}
        landmark = parsed.get("destination_landmark")
        if isinstance(landmark, str) and landmark.strip():
            destination["landmark"] = landmark.strip()

    amount = parsed.get("budget_amount_yuan")
    basis = parsed.get("budget_basis")
    budget = None
    if isinstance(amount, (int, float)) and not isinstance(amount, bool) and amount > 0:
        normalized_basis = basis if basis in ("per_night", "total") else "per_night"
        budget = (int(round(amount * 100)), normalized_basis)

    return {
        "destination": destination,
        "checkin": parsed.get("checkin"),
        "checkout": parsed.get("checkout"),
        "nights": _int(parsed.get("nights")),
        "rooms": _int(parsed.get("rooms")),
        "adults": _int(parsed.get("adults")),
        "children_ages": [int(a) for a in (parsed.get("children_ages") or []) if isinstance(a, (int, float))],
        "budget": budget,
        "must_include": [str(x) for x in (parsed.get("must_include") or [])],
        "must_exclude": [str(x) for x in (parsed.get("must_exclude") or [])],
        "waypoints": [str(x) for x in (parsed.get("waypoints") or [])],
    }
