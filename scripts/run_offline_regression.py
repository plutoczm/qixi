"""Single re-runnable offline regression entry (BE1 baseline + BE2–BE6 gates).

Runs the backend test suite with the repository-wide offline guards (see the
root ``conftest.py``: no outbound network, no supplier/model CLI, no personal
runtime writes), the frontend unit tests and production build, an offline
browser end-to-end pass (Playwright against the built static bundle with every
``/api/*`` faked in-browser), a real desktop-window launch/exit self-check, and
the three static gates.  Any non-zero child exit fails the whole gate, so this
is the command every later phase (S12.33 … S12.48) re-runs.

No real provider / map / model request is made: the backend suite runs under the
offline guards, the browser e2e routes every API call to synthetic fixtures on a
loopback static server, and the desktop probe only opens the offline bundle.

Usage:
    python -X utf8 scripts/run_offline_regression.py
Exit code 0 means every gate passed.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
NPM = "npm.cmd" if sys.platform.startswith("win") else "npm"

GATES: list[tuple[str, list[str], Path]] = [
    ("backend-tests", [sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-m", "not live"], ROOT),
    ("frontend-tests", [NPM, "run", "test"], FRONTEND),
    ("frontend-build", [NPM, "run", "build"], FRONTEND),
    ("browser-e2e", [sys.executable, "-X", "utf8", "scripts/run_browser_e2e.py",
                     "offline-full-path.spec.ts", "travel.spec.ts"], ROOT),
    ("desktop-probe", [sys.executable, "-X", "utf8", "scripts/check_desktop_probe.py"], ROOT),
    ("doc-check", [sys.executable, "-X", "utf8", "scripts/check_docs.py"], ROOT),
    ("architecture", [sys.executable, "-X", "utf8", "scripts/check_architecture.py"], ROOT),
    ("web-contract", [sys.executable, "-X", "utf8", "scripts/export_web_contract.py", "--check"], ROOT),
]


def main() -> int:
    results = []
    failed = 0
    for name, command, cwd in GATES:
        completed = subprocess.run(command, cwd=cwd)
        ok = completed.returncode == 0
        failed += 0 if ok else 1
        results.append({"gate": name, "exit_code": completed.returncode, "ok": ok})
    print(json.dumps(
        {"status": "FAIL" if failed else "PASS", "gates": results},
        ensure_ascii=False, indent=2,
    ))
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())
