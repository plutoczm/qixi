"""BE5: the subprocess suppliers (FlyAI CLI/MCP, model bridge) are budgeted.

These transports cannot expose their raw HTTP, so the unified ledger counts one
unit per bounded invocation at the spawn boundary.  The tests prove the ledger is
reserved *before* the transport/process is touched and that an exhausted ledger
refuses the call without ever reaching the socket or the child process.
"""
from __future__ import annotations

import json
import threading

import pytest

from stay_agent.providers.data.request_quota import (
    SourceQuotaLedger,
    QuotaExhausted,
    set_ledger_for_testing,
)
from stay_agent.providers.data.flyai_client import (
    FlyAICliClient,
    FlyAIMCPClient,
    FlyAIError,
    TransportResponse,
)
from stay_agent.providers.llm import adapters


def _ledger(tmp_path, source_limits):
    return SourceQuotaLedger(
        tmp_path / "q.sqlite3", clock=lambda: 1000.0, policies=source_limits
    )


def test_flyai_cli_reserves_quota_and_blocks_when_exhausted(tmp_path):
    ledger = _ledger(tmp_path, {"flyai": (1, 1)})
    set_ledger_for_testing(ledger)
    calls: list[list[str]] = []

    def runner(command, env, timeout):
        calls.append(list(command))
        return 0, '{"status":0,"data":{"itemList":[]}}', ""

    try:
        client = FlyAICliClient("k", runner=runner)
        client.call_tool("search_hotels", {"destName": "广州"})
        assert ledger.known_count("flyai") == 1
        assert len(calls) == 1
        with pytest.raises(FlyAIError) as excinfo:
            client.call_tool("search_hotels", {"destName": "广州"})
        assert str(excinfo.value).startswith("RATE_LIMITED")
        # Exhausted ledger must never reach the subprocess.
        assert len(calls) == 1
        assert ledger.known_count("flyai") == 1
    finally:
        set_ledger_for_testing(None)


def test_flyai_mcp_reserves_quota_and_blocks_when_exhausted(tmp_path):
    ledger = _ledger(tmp_path, {"flyai": (1, 1)})
    set_ledger_for_testing(ledger)
    sent: list[str] = []

    inner = json.dumps({"status": 0, "data": {"itemList": []}})
    body = json.dumps({"result": {"content": [{"text": inner}]}}).encode()

    def transport(url, headers, raw, timeout):
        sent.append(url)
        return TransportResponse(200, "application/json", body)

    try:
        client = FlyAIMCPClient("k", transport=transport)
        client.call_tool("search_hotels", {"destName": "广州"})
        assert ledger.known_count("flyai") == 1
        assert len(sent) == 1
        with pytest.raises(FlyAIError) as excinfo:
            client.call_tool("search_hotels", {"destName": "广州"})
        assert str(excinfo.value).startswith("RATE_LIMITED")
        assert len(sent) == 1
    finally:
        set_ledger_for_testing(None)


def _route():
    from types import SimpleNamespace

    return SimpleNamespace(provider="deepseek", model="deepseek-flash")


def test_model_bridge_reserves_quota_and_blocks_before_spawn(monkeypatch, tmp_path):
    monkeypatch.setattr(adapters, "ROOT", tmp_path)

    def _raise(_source):
        raise QuotaExhausted("RATE_LIMITED")

    monkeypatch.setattr(adapters, "reserve_http", _raise)

    def _no_spawn(*args, **kwargs):
        raise AssertionError("subprocess must not be spawned when quota is exhausted")

    monkeypatch.setattr(adapters.subprocess, "Popen", _no_spawn)

    transport = adapters.NodeTransport()
    with pytest.raises(adapters.AdapterError) as excinfo:
        transport.generate(
            _route(), "system", "prompt", {"type": "object", "properties": {}},
            threading.Event(),
        )
    assert str(excinfo.value).startswith("RATE_LIMITED")


def test_model_bridge_reserves_before_touching_process(monkeypatch, tmp_path):
    monkeypatch.setattr(adapters, "ROOT", tmp_path)
    recorded: list[str] = []
    monkeypatch.setattr(adapters, "reserve_http", lambda source: recorded.append(source))

    def _fail_spawn(*args, **kwargs):
        raise OSError("spawn disabled in test")

    monkeypatch.setattr(adapters.subprocess, "Popen", _fail_spawn)

    transport = adapters.NodeTransport()
    with pytest.raises(OSError):
        transport.generate(
            _route(), "system", "prompt", {"type": "object", "properties": {}},
            threading.Event(),
        )
    assert recorded == ["model"]
