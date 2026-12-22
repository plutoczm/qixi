"""Single re-runnable offline regression entry (BE1 baseline + BE2–BE6 gates).

Runs the backend test suite with the repository-wide offline guards (see the
root ``conftest.py``: no outbound network, no supplier/model CLI, no personal
runtime writes), the frontend unit tests and production build, an offline
browser end-to-end pass (Playwright against the built static bundle with every
``/api/*`` faked in-browser), a real desktop-window launch/exit self-check, the
data/evaluation asset gate (EV4), and the three static gates.  Any non-zero child
exit fails the whole gate, so this is the command every later phase re-runs.

No real provider / map / model request is made: the backend suite runs under the
offline guards, the browser e2e routes every API call to synthetic fixtures on a
loopback static server, and the desktop probe only opens the offline bundle.

Browser e2e scope: the gate runs the maintained offline specs whose selectors
match the current ``App.tsx`` UI (offline-full-path / travel / card-walk-ranking /
nearby-ui / r107-destination / r114-manual-identity / eval-console /
tuniu-default).  The remaining legacy spec
files (branch-walk, candidate-compare, map-first, named-hotel, natural-query,
price-web, r68-p6-offline-render, r70-ac14-bed, r73-p7-decision, recall,
recall-continuation) target controls/regions that were later
removed or renamed in the UI (e.g. the "比较多家餐厅周边住宿" toggle and
"从一个目的地开始" placeholder no longer exist), so they cannot pass against the
current bundle and are tracked as spec-rewrite debt rather than silently included.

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
                     "offline-full-path.spec.ts", "travel.spec.ts",
                     "card-walk-ranking.spec.ts", "nearby-ui.spec.ts",
                     "r107-destination.spec.ts", "r114-manual-identity.spec.ts",
                     "eval-console.spec.ts", "tuniu-default.spec.ts"], ROOT),
    ("eval-assets", [sys.executable, "-X", "utf8", "scripts/evaluation/check_eval_assets.py"], ROOT),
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
