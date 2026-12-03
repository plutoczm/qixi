"""Negative cases proving the offline isolation guards actually block egress.

These are the BE02 "负向用例" from the spec: each guard in ``conftest.py`` must
be shown to fail an accidental outbound request, while legitimate loopback and
local-tooling paths stay usable.  S12.32.
"""

from __future__ import annotations

import http.client
import socket
import subprocess
import sys

import pytest

import conftest as iso


def test_outbound_tcp_connect_is_blocked():
    with pytest.raises(iso.OfflineViolation):
        socket.create_connection(("203.0.113.7", 443))


def test_outbound_raw_socket_connect_is_blocked():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        with pytest.raises(iso.OfflineViolation):
            sock.connect(("203.0.113.7", 443))
    finally:
        sock.close()


def test_external_dns_lookup_is_blocked():
    with pytest.raises(iso.OfflineViolation):
        socket.getaddrinfo("example.com", 443)


def test_http_client_to_external_host_is_blocked():
    connection = http.client.HTTPConnection("example.com", 80, timeout=1)
    try:
        with pytest.raises(iso.OfflineViolation):
            connection.request("GET", "/")
    finally:
        connection.close()


def test_supplier_flyai_cli_is_blocked():
    with pytest.raises(iso.OfflineViolation):
        subprocess.run(
            ["node", "runtime/vendor/flyai-cli/dist/flyai-bundle.cjs", "search-hotel"],
            check=False,
        )


def test_model_bridge_cli_is_blocked():
    with pytest.raises(iso.OfflineViolation):
        subprocess.run(["node", "tools/model-bridge/bridge.mjs"], check=False)


def test_local_loopback_and_local_subprocess_stay_allowed():
    # Loopback resolution is allowed so a local test server could still run.
    assert socket.getaddrinfo("localhost", 0)
    # Local helper subprocesses are not blocked (tooling tests depend on them).
    result = subprocess.run(
        [sys.executable, "-c", "print('ok')"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0 and "ok" in result.stdout


def test_importing_backend_main_skips_default_live_app():
    import stay_agent.main as backend

    # No personal runtime store is created and no live app is built at import.
    assert backend.app is None
