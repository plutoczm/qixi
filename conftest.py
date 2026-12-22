"""Repository-wide offline test isolation (BE1 / S12.32).

Every pytest run of this project executes with three hard boundaries so the
backend baseline can be reproduced without quota, secrets or personal data:

1. **No outbound network.**  Non-loopback DNS lookups and TCP connects are
   refused with :class:`OfflineViolation`.  In-process ASGI ``TestClient``
   (httpx transport) never opens a socket, so all existing tests keep working.
2. **No supplier / model CLI.**  ``subprocess`` invocations that would launch
   the FlyAI hotel CLI bundle or the model bridge are refused.  Local helper
   subprocesses (``python``, ``git`` …) stay allowed so tooling tests keep
   running.
3. **No personal runtime writes.**  ``XUNQI_SKIP_DEFAULT_APP`` stops
   ``stay_agent.main`` from building the live app (and its personal SQLite
   store) at import time, and ``XUNQI_RUNTIME_DIR`` points any offline store at
   a throwaway temp directory.

The negative-case suite ``tests/backend/test_offline_isolation.py`` proves each
boundary actually fires; the guards here are the enforcement, not a soft filter.
"""

from __future__ import annotations

import ipaddress
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys as _sys
import tempfile

import pytest

REPO_ROOT = Path(__file__).resolve().parent


class OfflineViolation(RuntimeError):
    """Raised when a test attempts to leave the offline sandbox."""


# ---------------------------------------------------------------------------
# 1. Environment isolation — applied at import time, before pytest imports any
#    test module (collection) and therefore before stay_agent.main is imported.
# ---------------------------------------------------------------------------
_ISOLATED_RUNTIME = Path(tempfile.mkdtemp(prefix="xunqi-pytest-runtime-"))
os.environ["XUNQI_SKIP_DEFAULT_APP"] = "1"
os.environ.setdefault("XUNQI_RUNTIME_DIR", str(_ISOLATED_RUNTIME))
# The durable per-source HTTP quota ledger is opt-in per test: disable the
# process default so legacy transport tests never write quota, and let the BE5
# tests install an explicit fake-clock ledger instead.
os.environ["XUNQI_DISABLE_HTTP_QUOTA"] = "1"
# Keep mode resolution deterministic: developer tooling must be opt-in per test.
os.environ.pop("XUNQI_OPEN_MODE", None)
os.environ.pop("XUNQI_DEV_UNLOCK", None)

# Even a service/store built with its *default* path must not touch the personal
# runtime.  Redirect the module-level roots that default paths derive from so
# create_app()/ConversationService()/the tuniu budget ledger resolve into the
# throwaway temp dir.  Importing stay_agent.main here is inert because
# XUNQI_SKIP_DEFAULT_APP is already set.
if str(REPO_ROOT / "backend") not in _sys.path:
    _sys.path.insert(0, str(REPO_ROOT / "backend"))

import stay_agent.conversation as _backend_conversation  # noqa: E402
import stay_agent.main as _backend_main  # noqa: E402

_backend_main.ROOT = _ISOLATED_RUNTIME
_backend_conversation.ROOT = _ISOLATED_RUNTIME
try:
    import stay_agent.providers.data.tuniu_budget as _tuniu_budget  # noqa: E402

    _tuniu_budget.LEDGER_PATH = _ISOLATED_RUNTIME / "runtime" / "tuniu_http_attempts.sqlite3"
except Exception:  # pragma: no cover - optional dependency surface
    pass


# ---------------------------------------------------------------------------
# 2. Network boundary.
# ---------------------------------------------------------------------------
def _host_text(host) -> str | None:
    if host is None:
        return None
    if isinstance(host, bytes):
        try:
            return host.decode("ascii")
        except UnicodeError:
            return None
    return str(host)


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def _is_local(host) -> bool:
    """True for loopback / unspecified / localhost addresses only."""
    text = _host_text(host)
    if not text:
        return True
    if text.lower() == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_unspecified


_real_create_connection = socket.create_connection
_real_socket_connect = socket.socket.connect
_real_getaddrinfo = socket.getaddrinfo


def _guarded_create_connection(address, *args, **kwargs):
    host = address[0] if isinstance(address, tuple) and address else address
    if not _is_local(host):
        raise OfflineViolation(
            f"outbound TCP connect blocked by offline test isolation: {address!r}"
        )
    return _real_create_connection(address, *args, **kwargs)


def _guarded_socket_connect(self, address):
    if (
        self.family in (socket.AF_INET, socket.AF_INET6)
        and isinstance(address, tuple)
        and address
        and not _is_local(address[0])
    ):
        raise OfflineViolation(
            f"outbound TCP connect blocked by offline test isolation: {address!r}"
        )
    return _real_socket_connect(self, address)


def _guarded_getaddrinfo(host, *args, **kwargs):
    text = _host_text(host)
    if text and not _is_local(text) and not _is_ip_literal(text):
        raise OfflineViolation(
            f"external DNS lookup blocked by offline test isolation: {text!r}"
        )
    return _real_getaddrinfo(host, *args, **kwargs)


socket.create_connection = _guarded_create_connection
socket.socket.connect = _guarded_socket_connect
socket.getaddrinfo = _guarded_getaddrinfo


# ---------------------------------------------------------------------------
# 3. Supplier / model CLI boundary (subprocess.Popen covers run/check_output).
# ---------------------------------------------------------------------------
_real_popen = subprocess.Popen

_BLOCKED_CLI_MARKERS = (
    "flyai-bundle",
    "flyai-cli",
    "search-hotel",
    "model-bridge",
    "bridge.mjs",
)


def _guarded_popen(args, *arg, **kwargs):
    if isinstance(args, (list, tuple)):
        rendered = " ".join(str(part) for part in args)
    else:
        rendered = str(args)
    lowered = rendered.lower()
    for marker in _BLOCKED_CLI_MARKERS:
        if marker in lowered:
            raise OfflineViolation(
                "supplier/model CLI launch blocked by offline test isolation: "
                f"{rendered[:200]}"
            )
    return _real_popen(args, *arg, **kwargs)


subprocess.Popen = _guarded_popen


# ---------------------------------------------------------------------------
# Restore process-global patches and clean the temp runtime after the session.
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session", autouse=True)
def _offline_isolation_lifecycle():
    yield
    socket.create_connection = _real_create_connection
    socket.socket.connect = _real_socket_connect
    socket.getaddrinfo = _real_getaddrinfo
    subprocess.Popen = _real_popen
    shutil.rmtree(_ISOLATED_RUNTIME, ignore_errors=True)


@pytest.fixture
def generated_requirements(tmp_path, monkeypatch):
    """Build fresh EV2 templates without overwriting the signed EV5 assets."""
    from scripts.evaluation import build_local_eval_sets as builder
    from stay_agent.devmode.eval_datasets import load_dataset

    monkeypatch.setattr(builder, "PUBLIC", tmp_path)
    builder.build_requirement()
    return tuple(
        load_dataset("requirement", tmp_path / f"requirement.{split}.jsonl", allowed_root=tmp_path)
        for split in ("dev", "test")
    )
