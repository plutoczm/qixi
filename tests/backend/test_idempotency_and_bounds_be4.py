"""BE4 / S12.40-S12.41: idempotency semantics and bounded execution.

Formal entry (ConversationService) is exercised here; the Dev drill idempotency
path (NodeRunner) is covered by its own test in this module so the two idempotency
implementations are verified separately, as the spec requires.
"""
from datetime import date
import json
import threading
import time
from uuid import uuid4

import pytest

from stay_agent.contracts import InterpretRequest, CancelInterpretRequest
from stay_agent.conversation import ConversationService
from stay_agent.conversation_store import ConversationStore, ConversationError
from stay_agent.generation import ModelRoute
from stay_agent.providers.llm.adapters import AdapterResult, AdapterError


@pytest.fixture(autouse=True)
def isolated_day_and_credentials(monkeypatch):
    for module in ("stay_agent.contracts", "stay_agent.condition_rules", "stay_agent.conversation"):
        monkeypatch.setattr(module + ".china_today", lambda: date(2026, 10, 17))
    monkeypatch.setattr("stay_agent.conversation.load_setting", lambda *a, **k: None)


def change(field, value, evidence):
    return {"field": field, "value": value, "evidence": evidence}


def raw(changes, notes=None):
    return json.dumps({"changes": changes, "notes": notes or []}, ensure_ascii=False)


def initial(city="广州"):
    return raw(
        [
            change("place", city, city),
            change("place_type", "城市", city),
            change("check_in", "2026-11-07", "2026年11月7日"),
            change("nights", 1, "住1晚"),
            change("adults", 2, "每房2成人"),
            change("rooms", 1, "1间房"),
            change("children_count", 0, "无儿童"),
            change("budget_fen", 20000, "每房每晚200元"),
            change("budget_basis", "room_night", "每房每晚200元"),
        ]
    )


def message(city="广州"):
    return city + "，2026年11月7日入住，住1晚，1间房，每房2成人，无儿童，每房每晚200元。"


class FakeRouter:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = []
        self.lock = threading.Lock()

    def resolve(self, provider="deepseek"):
        if provider != "deepseek":
            raise AdapterError("PROVIDER_DISABLED")
        return ModelRoute("deepseek", "deepseek-flash")

    def generate(self, route, system, prompt, schema, cancelled, **kwargs):
        with self.lock:
            self.calls.append((route, prompt, cancelled))
            output = self.outputs.pop(0)
        if isinstance(output, Exception):
            raise output
        if callable(output):
            output = output(cancelled)
        return AdapterResult(route.provider, route.model, output, {}, "json_object")


def blocking(event, payload):
    def produce(cancelled):
        event.wait(5)
        return payload

    return produce


@pytest.fixture
def service(tmp_path):
    instances = []

    def make(outputs):
        router = FakeRouter(outputs)
        svc = ConversationService(
            ConversationStore(tmp_path / (uuid4().hex + ".db")), router, data_mode="test"
        )
        instances.append(svc)
        return svc, router

    yield make
    for instance in instances:
        instance.close()


def request(text, revision=0, seq=1, opid=None, inputs=None, provider="deepseek"):
    return InterpretRequest(
        operation_id=opid or uuid4().hex,
        expected_revision=revision,
        client_sequence=seq,
        user_inputs=inputs or [text],
        provider=provider,
    )


def wait(svc, cid, timeout=3.0):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        state = svc.view(cid)
        if state.status not in ("queued", "running", "validating"):
            return state
        time.sleep(0.005)
    raise AssertionError("operation did not finish")


def wait_called(router, timeout=2.0):
    until = time.monotonic() + timeout
    while time.monotonic() < until and not router.calls:
        time.sleep(0.005)


# --- S12.40: idempotency key semantics ------------------------------------

def test_running_replay_same_key_same_params_does_not_reissue(service):
    event = threading.Event()
    svc, router = service([blocking(event, initial())])
    cid = svc.create().conversation_id
    opid = uuid4().hex
    req = request(message(), opid=opid)
    svc.start(cid, req)
    wait_called(router)
    again = svc.start(cid, req)  # same operation key + same params
    assert again.operation_id == opid
    event.set()
    wait(svc, cid)
    assert len(router.calls) == 1  # the external action ran once only


def test_same_key_different_params_is_a_conflict(service):
    event = threading.Event()
    svc, router = service([blocking(event, initial())])
    cid = svc.create().conversation_id
    opid = uuid4().hex
    svc.start(cid, request(message(), opid=opid))
    wait_called(router)
    with pytest.raises(ConversationError) as excinfo:
        svc.start(cid, request("改去杭州，每房每晚150元", opid=opid))
    assert excinfo.value.code == "OPERATION_CONFLICT"
    event.set()
    wait(svc, cid)


def test_success_replay_returns_cached_view_without_new_call(service):
    svc, router = service([initial()])
    cid = svc.create().conversation_id
    opid = uuid4().hex
    svc.start(cid, request(message(), opid=opid))
    first = wait(svc, cid)
    assert first.status == "succeeded" and first.revision == 1
    assert len(router.calls) == 1
    again = svc.start(cid, request(message(), opid=opid))  # replay after success
    assert again.operation_id == opid and again.revision == 1
    assert len(router.calls) == 1  # no second external call


def test_expired_conversation_start_reports_expired(tmp_path):
    now = [1000.0]
    store = ConversationStore(tmp_path / "c.db", clock=lambda: now[0])
    svc = ConversationService(store, FakeRouter([initial()]), data_mode="test")
    try:
        cid = svc.create().conversation_id
        now[0] += 1801  # absolute TTL elapsed
        with pytest.raises(ConversationError) as excinfo:
            svc.start(cid, request(message()))
        assert excinfo.value.code == "CONVERSATION_EXPIRED"
    finally:
        svc.close()


# --- S12.41: bounded execution and slot release ---------------------------

def test_capacity_is_bounded_and_third_task_is_busy(service):
    event = threading.Event()
    svc, router = service([blocking(event, initial()), blocking(event, initial())])
    svc.slots = threading.BoundedSemaphore(2)  # synthetic capacity of 2
    c1 = svc.create().conversation_id
    c2 = svc.create().conversation_id
    c3 = svc.create().conversation_id
    svc.start(c1, request(message(), opid=uuid4().hex))
    svc.start(c2, request(message(), opid=uuid4().hex))
    with pytest.raises(ConversationError) as excinfo:
        svc.start(c3, request(message(), opid=uuid4().hex))
    assert excinfo.value.code == "MODEL_BUSY"
    event.set()
    wait(svc, c1)
    wait(svc, c2)
    assert svc.slots._value == 2  # all slots handed back


def test_slots_released_on_success(service):
    base = 4
    svc, _ = service([initial()])
    assert svc.slots._value == base
    cid = svc.create().conversation_id
    svc.start(cid, request(message()))
    wait(svc, cid)
    assert svc.slots._value == base


def test_slots_released_on_cancel(service):
    base = 4
    event = threading.Event()
    svc, router = service([blocking(event, initial())])
    cid = svc.create().conversation_id
    opid = uuid4().hex
    svc.start(cid, request(message(), opid=opid))
    wait_called(router)
    svc.cancel(cid, CancelInterpretRequest(operation_id=opid, client_sequence=1))
    event.set()
    state = wait(svc, cid)
    assert state.status == "cancelled"
    assert svc.slots._value == base


def test_slots_released_on_timeout(service, monkeypatch):
    base = 4
    svc, _ = service([initial()])
    captured = {}

    def fake_submit(fn, *args):
        captured["args"] = (fn, args)

    monkeypatch.setattr(svc.pool, "submit", fake_submit)
    cid = svc.create().conversation_id
    svc.start(cid, request(message()))
    fn, args = captured["args"]
    args = list(args)
    args[4] = 0.0  # deadline already elapsed -> TIMEOUT before any generate
    fn(*args)
    state = svc.view(cid)
    assert state.status == "timed_out"
    assert svc.slots._value == base


def test_slots_released_on_failure(service):
    base = 4
    svc, _ = service(["not json", "not json"])
    cid = svc.create().conversation_id
    svc.start(cid, request(message()))
    state = wait(svc, cid)
    assert state.status == "failed" and state.error.code == "INVALID_MODEL_OUTPUT"
    assert svc.slots._value == base


# --- S12.40: Dev drill idempotency, tested separately from the formal entry ---

def test_dev_drill_operation_key_is_idempotent():
    from stay_agent.devmode.reliability import NodeRunner

    runner = NodeRunner()
    ran = []

    def step(state):
        ran.append(1)
        produced = dict(state)
        produced["n"] = produced.get("n", 0) + 1
        return produced

    first = runner.run("drill-key", [("a", step)])
    second = runner.run("drill-key", [("a", step)])
    assert first.ok and first.replayed is False
    assert second.replayed is True
    assert ran == [1]  # steps are not re-run on replay
    assert second.state == first.state


def test_dev_drill_same_key_concurrent_runs_step_once():
    """Two callers entering the *same* key at the same time must run one time.

    Before the fix the cache was written only after the steps finished, so both
    concurrent callers missed it and executed the steps twice (提交2次/执行2次).
    """
    import concurrent.futures as cf

    from stay_agent.devmode.reliability import NodeRunner

    runner = NodeRunner()
    count = []
    started = threading.Event()
    release = threading.Event()

    def step(state):
        count.append(1)
        started.set()
        release.wait(5)  # hold the run open so the second call overlaps it
        return {"n": state.get("n", 0) + 1}

    def call():
        return runner.run("dup-key", [("a", step)])

    with cf.ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(call)
        assert started.wait(5)
        second = pool.submit(call)  # same key, while the first is still running
        time.sleep(0.05)           # give a naive impl the chance to double-run
        release.set()
        r1, r2 = first.result(5), second.result(5)

    assert count == [1]  # the step executed exactly once
    assert sorted(r.replayed for r in (r1, r2)) == [False, True]
    assert r1.state == r2.state == {"n": 1}


def test_dev_drill_same_key_different_params_conflicts():
    from stay_agent.devmode.reliability import NodeRunner, RunConflict

    runner = NodeRunner()
    runner.run("k", [("a", lambda s: {"n": 1})], params={"city": "广州"})
    with pytest.raises(RunConflict):
        runner.run("k", [("a", lambda s: {"n": 1})], params={"city": "杭州"})


def test_dev_drill_concurrent_different_params_conflicts():
    import concurrent.futures as cf

    from stay_agent.devmode.reliability import NodeRunner, RunConflict

    runner = NodeRunner()
    ran = []
    started = threading.Event()
    release = threading.Event()

    def step(state):
        ran.append(1)
        started.set()
        release.wait(5)
        return {"n": 1}

    def call(params):
        return runner.run("k2", [("a", step)], params=params)

    with cf.ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(call, {"city": "A"})
        assert started.wait(5)
        second = pool.submit(call, {"city": "B"})
        with pytest.raises(RunConflict):
            second.result(5)
        release.set()
        first.result(5)
    assert ran == [1]
