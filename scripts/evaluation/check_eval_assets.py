"""EV4 / S12.59 data + evaluation asset gate.

Re-runnable, offline validation of the versioned evaluation assets that the
workbench and the offline runner read:

* the synthetic requirement sets (dev + test) and the workflow set load through
  the strict EV2 loader (schema, origin, duplicates and split-leakage checks);
* the frozen ``manifest.json`` versions and counts agree with the files on disk;
* the dev / test scenario families stay disjoint;
* the real historical replay set (Git-ignored, optional) also loads when present,
  but its absence is reported honestly as a known gap rather than fabricated.

Nothing here contacts a network, runs the collector, or reads a personal
database. Prints a JSON report and exits non-zero on any failure.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from stay_agent.devmode import eval_datasets  # noqa: E402

PUBLIC_ROOT = ROOT / "datasets" / "evaluation"
REAL_ROOT = ROOT / "runtime" / "evaluation"

CHECKS: list[dict] = []


def _record(name: str, ok: bool, detail: str) -> None:
    CHECKS.append({"check": name, "ok": ok, "detail": detail})


def _load(kind: str, path: Path):
    allowed = PUBLIC_ROOT if PUBLIC_ROOT in path.parents else REAL_ROOT
    return eval_datasets.load_dataset(kind, path, allowed_root=allowed)


def main() -> int:
    manifest = json.loads((PUBLIC_ROOT / "manifest.json").read_text(encoding="utf-8"))
    datasets = manifest.get("datasets", {})
    _record("manifest-schema", manifest.get("schema_version") == eval_datasets.SCHEMA_VERSION,
            "schema_version=%s" % manifest.get("schema_version"))

    req = datasets.get("requirement", {})
    dev = _load("requirement", PUBLIC_ROOT / "requirement.dev.jsonl")
    test = _load("requirement", PUBLIC_ROOT / "requirement.test.jsonl")
    _record("requirement-dev", len(dev) == req.get("dev"), "dev=%d expected=%s" % (len(dev), req.get("dev")))
    _record("requirement-test", len(test) == req.get("test"), "test=%d expected=%s" % (len(test), req.get("test")))
    _record("requirement-total", len(dev) + len(test) == req.get("total"),
            "total=%d expected=%s" % (len(dev) + len(test), req.get("total")))

    dev_families = {row.get("scenario_family") for row in dev}
    test_families = {row.get("scenario_family") for row in test}
    overlap = sorted(f for f in dev_families & test_families if f)
    _record("split-family-disjoint", not overlap, "overlap=%s" % overlap)

    workflow = _load("workflow", PUBLIC_ROOT / "workflow.jsonl")
    _record("workflow-total", len(workflow) == datasets.get("workflow", {}).get("total"),
            "workflow=%d expected=%s" % (len(workflow), datasets.get("workflow", {}).get("total")))

    replay_path = REAL_ROOT / "replay" / "cleaned-replay.jsonl"
    if replay_path.is_file():
        replay = _load("replay", replay_path)
        _record("replay-loads", len(replay) > 0, "replay=%d rows (real, Git-ignored)" % len(replay))
    else:
        _record("replay-present", True, "replay set absent in this checkout (known gap, not fabricated)")

    _record("no-unknown-origin", all(row.get("origin") in ("synthetic", "historical") for row in dev + test + workflow),
            "origins ok")

    failed = [check for check in CHECKS if not check["ok"]]
    print(json.dumps({
        "status": "FAIL" if failed else "PASS",
        "checks": CHECKS,
        "counts": {"requirement_dev": len(dev), "requirement_test": len(test), "workflow": len(workflow)},
    }, ensure_ascii=False, indent=2))
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())
