"""Opt-in acceptance: launch the packaged desktop EXE, verify it becomes healthy,
then ask it to exit gracefully and confirm it releases the port.

This exercises the *real* `dist/windows/寻栖.exe` launcher (WinForms tray that
starts `scripts/tray_server.py` and opens a pywebview window).  It is opt-in and
NOT part of the default offline gate because it needs:

* a real interactive desktop session (tray icon + frameless window),
* a free TCP port 8000 (the launcher hard-codes it and refuses to bind if busy),
* the installed project Python 3.12 ``xunqi`` environment.

Database isolation: the launcher inherits the parent environment, so setting
``XUNQI_RUNTIME_DIR`` to a fresh temp directory keeps every SQLite file
(search/conversation/quota) under that temp dir.  The launcher's own
``runtime/launcher`` log and exit marker still live in the project tree (that is
where it validates them), but no personal application database is touched.

No supplier/model request is made: the server only binds a socket on startup, and
no search is submitted.

Run:  python -X utf8 scripts/check_exe_launch.py
Print a JSON verdict; exit 0 on PASS/SKIP, 1 on FAIL.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from urllib import request as urlrequest

ROOT = Path(__file__).resolve().parents[1]
EXE = ROOT / "dist" / "windows" / "寻栖.exe"
PORT = 8000
HEALTH = f"http://127.0.0.1:{PORT}/api/health"


def _port_free(port: int) -> bool:
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        probe.close()


def _health_ok() -> tuple[bool, dict | None]:
    try:
        with urlrequest.urlopen(HEALTH, timeout=0.8) as response:
            body = response.read(65536).decode("utf-8", "replace")
        data = json.loads(body)
    except Exception:
        return False, None
    ok = (
        data.get("status") == "ok"
        and data.get("data_mode") == "live"
        and data.get("provider") == "rollinggo"
    )
    return ok, data


def _pids(image: str) -> set[int]:
    try:
        out = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH", "/FI", f"IMAGENAME eq {image}"],
            capture_output=True, text=True, timeout=5,
        ).stdout
    except Exception:
        return set()
    found: set[int] = set()
    for line in out.splitlines():
        cells = [cell.strip('"') for cell in line.split('","')]
        if cells and cells[0].strip('"').lower() == image.lower() and len(cells) > 1:
            try:
                found.add(int(cells[1].strip('"')))
            except ValueError:
                pass
    return found


def main() -> int:
    if not EXE.is_file():
        print(json.dumps({"status": "SKIP", "reason": f"exe missing: {EXE}"}))
        return 0
    if sys.version_info[:2] != (3, 12) or Path(sys.prefix).name.lower() != "xunqi":
        print(json.dumps({"status": "SKIP", "reason": "not the project Python 3.12 xunqi env"}))
        return 0
    if not _port_free(PORT):
        print(json.dumps({"status": "SKIP", "reason": f"port {PORT} already in use; close the running app first"}))
        return 0

    runtime = Path(tempfile.mkdtemp(prefix="xunqi-exe-accept-"))
    env = dict(os.environ)
    env["XUNQI_RUNTIME_DIR"] = str(runtime)

    pythonw_before = _pids("pythonw.exe")
    result = {
        "status": "FAIL", "exe": str(EXE), "isolated_runtime": str(runtime),
        "started": False, "health_ok": False, "health_seconds": None,
        "window_seen": False, "quit_signal": False, "exe_exited": False,
        "port_released": False, "forced_kill": False, "limitations": [],
    }
    proc = None
    try:
        proc = subprocess.Popen([str(EXE)], env=env, cwd=str(ROOT))
        result["started"] = True
        start = time.monotonic()
        health = None
        while time.monotonic() - start < 45:
            if proc.poll() is not None:
                result["limitations"].append("launcher exited before healthy (port busy or build missing?)")
                break
            ok, health = _health_ok()
            if ok:
                result["health_ok"] = True
                result["health_seconds"] = round(time.monotonic() - start, 2)
                break
            time.sleep(0.5)
        result["health_body"] = health
        if result["health_ok"]:
            # Let the launcher open its frameless pywebview window.
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                if _pids("pythonw.exe") - pythonw_before:
                    result["window_seen"] = True
                    break
                time.sleep(0.5)

        # Graceful exit path: a second --quit invocation signals the running tray.
        quit_run = subprocess.run([str(EXE), "--quit"], timeout=10)
        result["quit_signal"] = quit_run.returncode == 0
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                result["exe_exited"] = True
                break
            time.sleep(0.3)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if _port_free(PORT):
                result["port_released"] = True
                break
            time.sleep(0.3)
        ok = (result["health_ok"] and result["exe_exited"] and result["port_released"])
        result["status"] = "PASS" if ok else "FAIL"
        return 0 if ok else 1
    finally:
        if proc is not None and proc.poll() is None:
            result["forced_kill"] = True
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                           capture_output=True, text=True)
        shutil.rmtree(runtime, ignore_errors=True)
        if result["status"] == "FAIL":
            print(json.dumps(result, ensure_ascii=False))
        else:
            print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    raise SystemExit(main())
