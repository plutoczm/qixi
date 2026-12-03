"""BE6 / S12.46: trace correlation, redaction and capability labelling."""
from __future__ import annotations

import json
import threading
from pathlib import Path

from fastapi.testclient import TestClient

import stay_agent.main as main_mod
from stay_agent.devmode import trace as dev_trace


def _settings_path() -> Path:
    from stay_agent.devmode import settings_path
    return settings_path(main_mod.ROOT)


def test_recorder_redacts_raw_inputs_and_secrets():
    recorder = dev_trace.TraceRecorder(capacity=10)
    recorder.start("run-redact", operation_id="op-1", request_id="req-1", conversation_id="conv-1")
    recorder.record(
        "interpret",
        "enter",
        user_inputs=["帮我找回龙观两居"],
        phone="13800138000",
        token="sk-abcdefghijklmnopqrstuvwx",
        note="auth Bearer abc.def.ghi",
    )
    events = recorder.events("run-redact")
    assert len(events) == 1
    payload = json.dumps(events, ensure_ascii=False)
    # raw originals never land in the trace
    assert "找回龙观两居" not in payload
    assert "13800138000" not in payload
    assert "sk-abcdefghijklmnopqrstuvwx" not in payload
    assert events[0]["user_inputs"] == "[redacted]"
    assert events[0]["phone"] == "[redacted]"
    assert "[redacted]" in events[0]["note"]
    # identity is attached to the run summary
    summary = {s["run_id"]: s for s in recorder.run_summaries()}["run-redact"]
    assert summary["operation_id"] == "op-1"
    assert summary["request_id"] == "req-1"
    assert summary["conversation_id"] == "conv-1"


def test_record_outside_a_run_does_not_bleed():
    recorder = dev_trace.TraceRecorder(capacity=10)
    # No start() in this context -> nothing may be attributed to any run.
    assert recorder.record("interpret", "enter") is None
    assert recorder.runs() == []


def test_concurrent_threads_do_not_cross_attribute():
    recorder = dev_trace.TraceRecorder(capacity=50)
    barrier = threading.Barrier(2, timeout=5)

    def worker(index):
        recorder.start(f"run-{index}", operation_id=f"op-{index}")
        barrier.wait()
        for _ in range(50):
            recorder.record("node", "step", tag=index)

    threads = [threading.Thread(target=worker, args=(i,)) for i in (0, 1)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    for index in (0, 1):
        events = recorder.events(f"run-{index}")
        assert len(events) == 50
        assert all(event["tag"] == index for event in events), "events leaked across threads"
    summaries = {s["run_id"]: s for s in recorder.run_summaries()}
    assert summaries["run-0"]["operation_id"] == "op-0"
    assert summaries["run-1"]["operation_id"] == "op-1"


def test_mode_check_gates_recording():
    flag = {"dev": False}
    recorder = dev_trace.TraceRecorder(capacity=10, mode_check=lambda: flag["dev"])
    recorder.start("user-run", operation_id="o-user")
    recorder.record("node", "step")
    assert recorder.runs() == []
    assert recorder.events("user-run") == []

    flag["dev"] = True
    recorder.start("dev-run", operation_id="o-dev")
    recorder.record("node", "step")
    assert recorder.runs() == ["dev-run"]
    assert len(recorder.events("dev-run")) == 1


def test_user_mode_stops_trace_and_settings_endpoint_switches_to_developer(monkeypatch):
    monkeypatch.delenv("XUNQI_OPEN_MODE", raising=False)
    monkeypatch.delenv("XUNQI_DEV_UNLOCK", raising=False)
    settings = _settings_path()
    existed = settings.exists()
    original = settings.read_bytes() if existed else None
    # Guarantee a clean user-mode start: a developer settings.json left by another
    # test in the shared temp runtime must not leak into this test.
    if settings.exists():
        settings.unlink()
    app = main_mod.create_app(web_root=Path(main_mod.ROOT) / "frontend" / "dist")
    try:
        recorder = dev_trace.get_recorder()
        recorder.start("u", operation_id="o1")
        recorder.record("node", "step")
        assert recorder.runs() == [], "user mode must not accumulate diagnostic traces"

        client = TestClient(app, base_url="http://127.0.0.1")
        # settings entry stays reachable in user mode; the tool surface does not.
        assert client.get("/api/dev/settings").status_code == 200
        assert client.get("/api/dev/workflow").status_code == 404

        switched = client.post("/api/dev/settings", json={"open_mode": "developer"})
        assert switched.status_code == 200
        assert client.get("/api/dev/workflow").status_code == 200

        health = client.get("/api/dev/health").json()
        assert health["tool_gate"] == "developer-only"
        assert health["settings_gate"] == "always"

        workflow = client.get("/api/dev/workflow").json()
        assert "declarative" in workflow["nature"]
        assert "representation only" in workflow["engine_role"]

        reliability = client.get("/api/dev/reliability").json()
        assert reliability["policy_scope"].startswith("evaluation/drill")

        metrics = client.get("/api/dev/metrics").json()
        assert metrics["scope"].startswith("synthetic offline fixture")

        # After the switch the recorder records and correlates by operation id.
        recorder.start("d", operation_id="o2")
        recorder.record("node", "step")
        assert recorder.runs() == ["d"]
        assert recorder.run_summaries()[0]["operation_id"] == "o2"
    finally:
        dev_trace.set_recorder(dev_trace.NullRecorder())
        if existed:
            settings.write_bytes(original)
        elif settings.exists():
            settings.unlink()
