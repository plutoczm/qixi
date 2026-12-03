"""BE3 / S12.36: XUNQI_RUNTIME_DIR must own *all* runtime state.

The database already moved with the env var, but settings and the developer
policy still hard-coded ``<root>/runtime``.  These tests pin the whole tree —
settings, policy, quota ledger — to the isolated directory, and prove nothing
leaks back into the project root.  Each assertion fails on the old path code.
"""
from pathlib import Path

import pytest

from stay_agent import runtime_paths
from stay_agent.devmode import load_open_mode, save_open_mode, settings_path
from stay_agent.devmode import policy as devpolicy
from stay_agent.providers.data import request_quota


def test_resolve_runtime_root_honours_override(tmp_path, monkeypatch):
    monkeypatch.setenv("XUNQI_RUNTIME_DIR", str(tmp_path))
    assert runtime_paths.resolve_runtime_root("C:/some/app") == tmp_path


def test_settings_and_policy_paths_follow_isolated_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("XUNQI_RUNTIME_DIR", str(tmp_path))
    assert settings_path(Path("C:/some/app")) == tmp_path / "settings.json"
    assert devpolicy.policy_path(Path("C:/some/app")) == tmp_path / "dev_policy.json"


def test_all_runtime_state_written_only_under_isolated_dir(tmp_path, monkeypatch):
    """End-to-end: writing settings, policy and the quota ledger all land in
    the isolated dir and never touch ``<root>/runtime``."""
    isolated = tmp_path / "isolated"
    isolated.mkdir()
    app_root = tmp_path / "approot"          # a project root *outside* the isolation
    app_root.mkdir()

    monkeypatch.setenv("XUNQI_RUNTIME_DIR", str(isolated))
    monkeypatch.setenv("XUNQI_DEV_UNLOCK", "1")
    monkeypatch.delenv(request_quota.DISABLE_ENV, raising=False)
    request_quota.set_ledger_for_testing(None)

    save_open_mode(app_root, "developer")
    devpolicy.save_override(app_root, {"retry": {"attempts": 1, "backoff_ms": 0}})
    request_quota.reserve_http("rollinggo")   # default durable ledger

    assert (isolated / "settings.json").exists()
    assert (isolated / "dev_policy.json").exists()
    assert (isolated / "http_quota.sqlite3").exists()
    assert not (app_root / "runtime").exists()   # nothing leaked to the root

    assert load_open_mode(app_root) == "developer"
    assert devpolicy.read_override(app_root)["retry"]["attempts"] == 1
