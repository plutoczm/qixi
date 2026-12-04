"""EV5/C: real-LLM interpreter tests with an injected fake router (no network)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

import pytest

from stay_agent.devmode import eval_datasets as ed
from stay_agent.devmode import eval_execution as ex
from stay_agent.devmode import eval_real_model as rm

PUBLIC = ROOT / "datasets" / "evaluation"


class FakeRouter:
    def __init__(self, texts):
        self._texts = list(texts)
        self.calls = 0
        self.route = SimpleNamespace(provider="deepseek", model="deepseek-flash")

    def resolve(self, provider="deepseek"):
        return self.route

    def generate(self, route, system, prompt, schema, cancelled, deadline=None):
        self.calls += 1
        text = self._texts.pop(0) if self._texts else "{}"
        return SimpleNamespace(text=text, usage={"prompt_tokens": 10, "completion_tokens": 5})


@pytest.fixture(scope="module")
def records():
    return ed.load_dataset("requirement", PUBLIC / "requirement.dev.jsonl", allowed_root=PUBLIC)


def test_requires_authorization(monkeypatch, records):
    monkeypatch.delenv(rm.AUTH_ENV, raising=False)
    with pytest.raises(rm.RealModelNotAuthorized):
        rm.RealModelInterpreter(max_calls=1, router=FakeRouter([]))


def test_requires_positive_budget(monkeypatch, records):
    monkeypatch.setenv(rm.AUTH_ENV, "1")
    with pytest.raises(rm.RealModelNotAuthorized):
        rm.RealModelInterpreter(max_calls=0, router=FakeRouter([]))


def test_real_ok_and_counts(monkeypatch, records):
    monkeypatch.setenv(rm.AUTH_ENV, "1")
    payload = json.dumps({"destination": {"name": "北京", "place_type": "city"}, "nights": 1, "rooms": 1, "adults": 2,
                          "checkin": "2026-12-17", "checkout": "2026-12-18"}, ensure_ascii=False)
    router = FakeRouter([payload, payload, payload])
    interp = rm.RealModelInterpreter(max_calls=3, router=router)
    run = ex.run_requirement(records[:3], interp)
    assert run.real_calls == 3 and run.fake_calls == 0
    assert interp.calls == 3
    assert router.calls == 3
    assert interp.usage.get("prompt_tokens") == 30
    assert all(s.status == ex.STATUS_OK for s in run.samples)


def test_budget_cap_marks_remaining_not_run(monkeypatch, records):
    monkeypatch.setenv(rm.AUTH_ENV, "1")
    payload = json.dumps({"night": 1}, ensure_ascii=False)
    interp = rm.RealModelInterpreter(max_calls=1, router=FakeRouter([payload]))
    run = ex.run_requirement(records[:3], interp)
    assert run.real_calls == 1 and run.fake_calls == 0
    statuses = [s.status for s in run.samples]
    assert statuses[0] == ex.STATUS_OK
    assert statuses[1] == ex.STATUS_NOT_RUN and statuses[2] == ex.STATUS_NOT_RUN
    assert run.samples[1].error == "real_model_budget_exhausted"


def test_bad_json_is_parse_error_but_counted(monkeypatch, records):
    monkeypatch.setenv(rm.AUTH_ENV, "1")
    interp = rm.RealModelInterpreter(max_calls=2, router=FakeRouter(["not json", "{}"]))
    run = ex.run_requirement(records[:2], interp)
    assert run.real_calls == 2
    assert run.samples[0].status == ex.STATUS_PARSE_ERROR


def test_router_error_is_failed_not_silent_fallback(monkeypatch, records):
    monkeypatch.setenv(rm.AUTH_ENV, "1")

    class BoomRouter(FakeRouter):
        def generate(self, *a, **k):
            raise RuntimeError("TIMEOUT")

    interp = rm.RealModelInterpreter(max_calls=1, router=BoomRouter([]))
    run = ex.run_requirement(records[:1], interp)
    assert run.real_calls == 1
    assert run.samples[0].status == ex.STATUS_FAILED
    assert run.samples[0].predicted is None
