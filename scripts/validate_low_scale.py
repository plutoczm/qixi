"""Low-scale local validation harness (BE6 / S12.47).

This runs a *small* synthetic conversation matrix (normal / duplicate / timeout /
cancel) against the real ``ConversationService`` entry point, using an injected
fake model router and an isolated temporary database, plus a hard block on
outbound sockets. It measures acceptance latency (the time to return from
``start``) separately from completion latency, and records operation status and
generate-call counts.

It is deliberately NOT a concurrency / throughput benchmark: it does not raise
real concurrency, does not talk to any provider, and its report must not be read
as real QPS or real upstream capacity. Broader fault coverage (out-of-order,
source failure, database lock, restart) is exercised by the deterministic test
suite; this script records where each scenario lives rather than re-running it.

Usage:
    python -X utf8 scripts/validate_low_scale.py [--out PATH]
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import socket
import sys
import tempfile
import threading
import time
from datetime import date, datetime, timezone
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

# The committed baseline's parser accepts these shared-input texts; keep in sync
# with tests/backend/test_conversation.py so the harness exercises the same path.
_TODAY = date(2026, 10, 17)


def _raw(changes):
    return json.dumps({"changes": changes, "notes": []}, ensure_ascii=False)


def _change(field, value, evidence):
    return {"field": field, "value": value, "evidence": evidence}


def _initial(city="广州"):
    return _raw(
        [
            _change("place", city, city),
            _change("place_type", "城市", city),
            _change("check_in", "2026-11-07", "2026年11月7日"),
            _change("nights", 1, "住1晚"),
            _change("adults", 2, "每房2成人"),
            _change("rooms", 1, "1间房"),
            _change("children_count", 0, "无儿童"),
            _change("budget_fen", 20000, "每房每晚200元"),
            _change("budget_basis", "room_night", "每房每晚200元"),
        ]
    )


def _message(city="广州"):
    return city + "，2026年11月7日入住，住1晚，1间房，每房2成人，无儿童，每房每晚200元。"


class FakeRouter:
    """Synthetic model route. Never touches the network."""

    def __init__(self, *, mode="ok", delay=0.005):
        self.mode = mode
        self.delay = delay
        self.calls = 0
        self.lock = threading.Lock()
        self.entered = threading.Event()

    def resolve(self, provider="deepseek"):
        from stay_agent.generation import ModelRoute

        if provider != "deepseek":
            from stay_agent.providers.llm.adapters import AdapterError

            raise AdapterError("PROVIDER_DISABLED")
        return ModelRoute("deepseek", "deepseek-flash")

    def generate(self, route, system, prompt, schema, cancelled, **kwargs):
        from stay_agent.providers.llm.adapters import AdapterError, AdapterResult

        with self.lock:
            self.calls += 1
        self.entered.set()
        if self.mode == "timeout":
            raise AdapterError("TIMEOUT")
        if self.mode == "cancel":
            cancelled.wait(2)
            return AdapterResult(route.provider, route.model, _initial(), {}, "json_object")
        time.sleep(self.delay)
        return AdapterResult(route.provider, route.model, _initial(), {}, "json_object")


def _wait_terminal(service, ident, timeout=3.0):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        state = service.view(ident)
        if state.status not in ("queued", "running", "validating"):
            return state
        time.sleep(0.005)
    raise AssertionError("operation did not reach a terminal state in time")


def _request(text, revision, seq, opid):
    from stay_agent.contracts import InterpretRequest

    return InterpretRequest(
        operation_id=opid,
        expected_revision=revision,
        client_sequence=seq,
        user_inputs=[text],
        provider="deepseek",
    )


def _one_scenario(name, *, mode, delay=0.005, cancel=False, replay=False):
    from stay_agent.conversation import ConversationService
    from stay_agent.conversation_store import ConversationStore

    tmp = tempfile.mkdtemp(prefix=f"xunqi-lowscale-{name}-")
    router = FakeRouter(mode=mode, delay=delay)
    service = ConversationService(
        ConversationStore(Path(tmp) / "conv.sqlite3"), router, data_mode="test"
    )
    try:
        created = service.create()
        ident = created.conversation_id
        opid = uuid4().hex
        first = _request(_message(), created.revision, 1, opid)
        started = time.perf_counter()
        service.start(ident, first)
        accepted = time.perf_counter()
        if cancel:
            # Wait until the (blocking) generate call has been entered, then cancel.
            router.entered.wait(1.0)
            from stay_agent.contracts import CancelInterpretRequest

            service.cancel(ident, CancelInterpretRequest(operation_id=opid, client_sequence=1))
        state = _wait_terminal(service, ident)
        finished = time.perf_counter()
        calls_after_first = router.calls
        replay_calls = None
        replay_status = None
        if replay:
            # Replay the exact same operation id + inputs: must be idempotent and
            # must not invoke the model again.
            replay_started = time.perf_counter()
            replay_view = service.start(ident, first)
            replay_status = replay_view.status
            replay_calls = router.calls - calls_after_first
            _ = replay_started
        return {
            "scenario": name,
            "accept_ms": round((accepted - started) * 1000, 3),
            "complete_ms": round((finished - started) * 1000, 3),
            "status": state.status,
            "generate_calls": calls_after_first,
            "replay_generate_calls": replay_calls,
            "replay_status": replay_status,
            "http_calls": 0,
        }
    finally:
        service.close()


def run_validation(out_dir: str | None = None) -> dict:
    """Run the matrix and return (and optionally persist) the report dict."""
    import stay_agent.condition_rules as condition_rules
    import stay_agent.contracts as contracts
    import stay_agent.conversation as conversation

    # Pin the clock and drop credentials so no live setting can be read.
    saved = []
    for module in (contracts, condition_rules, conversation):
        saved.append((module, module.china_today))
        module.china_today = lambda: _TODAY
    saved_setting = conversation.load_setting
    conversation.load_setting = lambda *a, **k: None
    try:
        matrix = [
            _one_scenario("normal", mode="ok"),
            _one_scenario("duplicate_replay", mode="ok", replay=True),
            _one_scenario("timeout", mode="timeout"),
            _one_scenario("cancel", mode="cancel", cancel=True),
        ]
    finally:
        for module, original in saved:
            module.china_today = original
        conversation.load_setting = saved_setting

    synthetic_ops = sum(max(1, item["generate_calls"]) for item in matrix)
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "environment": {
            "python": platform.python_version(),
            "platform": sys.platform,
            "data_mode": "synthetic/offline",
            "network": "blocked (socket.create_connection / socket.connect patched)",
            "providers": "fake router injected; no real model or map call",
        },
        "note": (
            "Low-scale synthetic validation, not a concurrency/QPS benchmark. "
            "Measured accept vs complete latency on this machine only; does not "
            "imply real upstream capacity."
        ),
        "conversation_matrix": matrix,
        "deterministic_fault_coverage": [
            {"scenario": "out_of_order_inputs", "test_ref": "tests/backend/test_conversation.py"},
            {"scenario": "source_failure_partial_unavailable", "test_ref": "tests/backend/test_degradation_be5.py"},
            {"scenario": "database_lock_retry", "test_ref": "tests/backend/test_conversation_store_retry.py"},
            {"scenario": "restart_recovery", "test_ref": "tests/backend/test_conversation.py"},
            {"scenario": "multi_source_offline", "test_ref": "tests/backend/test_multi_source_offline.py"},
        ],
        "totals": {
            "synthetic_operations": synthetic_ops,
            "real_provider_http_calls": 0,
        },
    }
    if out_dir is not None:
        target = Path(out_dir) / "low_scale.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def _isolate():
    """Standalone isolation: temp runtime + hard-block outbound sockets."""
    os.environ["XUNQI_SKIP_DEFAULT_APP"] = "1"
    os.environ["XUNQI_RUNTIME_DIR"] = tempfile.mkdtemp(prefix="xunqi-lowscale-runtime-")
    os.environ["XUNQI_DISABLE_HTTP_QUOTA"] = "1"
    os.environ.pop("XUNQI_OPEN_MODE", None)

    def _blocked(*args, **kwargs):
        raise RuntimeError("NETWORK_BLOCKED")

    socket.create_connection = _blocked  # type: ignore[assignment]
    socket.socket.connect = _blocked  # type: ignore[assignment]


def main(argv=None):
    parser = argparse.ArgumentParser(description="BE6 low-scale validation harness")
    parser.add_argument("--out", default=str(ROOT / "runtime" / "backend-hardening" / "BE6"))
    args = parser.parse_args(argv)
    _isolate()
    report = run_validation(out_dir=args.out)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
