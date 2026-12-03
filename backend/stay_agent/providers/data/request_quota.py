"""Unified per-source raw-HTTP quota ledger (BE5 / BE06).

Every *real* supplier HTTP attempt must pass through :func:`reserve_http` before
the socket is opened.  The reservation is written to a local SQLite ledger keyed
by source, so:

* initialisation, paging, retries and failed attempts are all counted (the
  reservation happens exactly once per transport entry, before the send);
* recreating a client or restarting the process does NOT reset the daily budget;
* a broken / locked / read-only ledger fails **closed** (the call is refused
  rather than silently escaping the budget);
* each source keeps its own limit and the project never raises a source's
  configured ceiling on its own (env may only tighten it).

The subprocess suppliers (FlyAI CLI, model bridge) cannot expose their raw HTTP
attempts to this process. They are counted once per bounded subprocess invocation
at the spawn boundary (source ``"flyai"`` and ``"model"``), so a runaway loop can
never exceed the project cap even though the exact upstream HTTP calls remain
"not provable" — they are never counted as if they were observable HTTP.
"""
from __future__ import annotations

from datetime import datetime
import os
from pathlib import Path
import sqlite3
import threading
import time
from zoneinfo import ZoneInfo

SHANGHAI = ZoneInfo("Asia/Shanghai")

#: Project-local safety caps (per source): (per-minute, per-day).  These are the
#: project's own ceilings, not a claim about any supplier's real quota.  They can
#: only be tightened from the environment, never raised here.
DEFAULT_POLICIES: dict[str, tuple[int, int]] = {
    "rollinggo": (8, 200),
    "tuniu": (5, 50),
    "amap": (10, 300),
    "tencent": (10, 300),
    "didi": (10, 300),
    # Subprocess suppliers: one unit per bounded invocation (see module docstring).
    "flyai": (4, 100),
    "model": (6, 200),
}
_HARD_CEILING_PER_MINUTE = 32
_HARD_CEILING_PER_DAY = 500

DISABLE_ENV = "XUNQI_DISABLE_HTTP_QUOTA"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    at_epoch REAL NOT NULL,
    shanghai_day TEXT NOT NULL,
    origin TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS attempts_source_epoch ON attempts(source, at_epoch);
CREATE UNIQUE INDEX IF NOT EXISTS attempts_origin
    ON attempts(origin) WHERE origin <> '';
"""


class QuotaExhausted(Exception):
    """Raised when a source has no budget left (or the ledger is unusable)."""

    def __init__(self, code: str = "REQUEST_LIMIT"):
        self.code = code if code in ("REQUEST_LIMIT", "RATE_LIMITED") else "REQUEST_LIMIT"
        super().__init__(self.code)


def _policy(source: str) -> tuple[int, int]:
    default = DEFAULT_POLICIES.get(source, (10, 200))
    minute, day = default

    def tightened(name: str, ceiling: int, current: int) -> int:
        raw = os.environ.get(name)
        if not raw:
            return current
        try:
            value = int(raw)
        except ValueError:
            return current
        if 1 <= value <= ceiling:
            return min(value, current)
        return current

    minute = tightened(f"XUNQI_QUOTA_{source.upper()}_PER_MINUTE", _HARD_CEILING_PER_MINUTE, minute)
    day = tightened(f"XUNQI_QUOTA_{source.upper()}_PER_DAY", _HARD_CEILING_PER_DAY, day)
    return minute, day


def default_ledger_path() -> Path:
    """Resolve at call time so an isolated ``XUNQI_RUNTIME_DIR`` always wins."""

    runtime = os.environ.get("XUNQI_RUNTIME_DIR")
    if runtime:
        base = Path(runtime)
    else:
        # backend/stay_agent/providers/data -> parents[4] == project root
        base = Path(__file__).resolve().parents[4] / "runtime"
    return base / "http_quota.sqlite3"


class SourceQuotaLedger:
    """Durable per-source minute/day counter over one SQLite file."""

    def __init__(self, path, *, clock=time.time, policies=None):
        self.path = Path(path)
        self.clock = clock
        self.policies = dict(policies) if policies else None
        self._lock = threading.Lock()

    # -- internals ---------------------------------------------------------
    def _open(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(str(self.path), timeout=2, isolation_level=None)
        db.execute("PRAGMA busy_timeout=2000")
        db.executescript(_SCHEMA)
        return db

    def _limits(self, source: str) -> tuple[int, int]:
        if self.policies is not None:
            return self.policies.get(source, DEFAULT_POLICIES.get(source, (10, 200)))
        return _policy(source)

    # -- public ------------------------------------------------------------
    def reserve(self, source: str) -> None:
        """Count one would-be HTTP attempt or raise :class:`QuotaExhausted`."""

        per_minute, per_day = self._limits(source)
        now = self.clock()
        day = datetime.fromtimestamp(now, SHANGHAI).date().isoformat()
        with self._lock:
            try:
                db = self._open()
            except (sqlite3.Error, OSError) as error:  # fail closed
                raise QuotaExhausted("REQUEST_LIMIT") from None
            try:
                db.execute("BEGIN IMMEDIATE")
                minute = db.execute(
                    "SELECT COUNT(*) FROM attempts WHERE source=? AND at_epoch>?",
                    (source, now - 60),
                ).fetchone()[0]
                if minute >= per_minute:
                    db.execute("ROLLBACK")
                    raise QuotaExhausted("RATE_LIMITED")
                daily = db.execute(
                    "SELECT COUNT(*) FROM attempts WHERE source=? AND shanghai_day=?",
                    (source, day),
                ).fetchone()[0]
                if daily >= per_day:
                    db.execute("ROLLBACK")
                    raise QuotaExhausted("REQUEST_LIMIT")
                db.execute(
                    "INSERT INTO attempts(source, at_epoch, shanghai_day, origin) VALUES (?,?,?, '')",
                    (source, now, day),
                )
                db.execute("COMMIT")
            except QuotaExhausted:
                raise
            except (sqlite3.Error, OSError):
                try:
                    db.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise QuotaExhausted("REQUEST_LIMIT") from None
            finally:
                db.close()

    def known_count(self, source: str, day: str | None = None) -> int:
        try:
            db = self._open()
        except (sqlite3.Error, OSError):
            return 0
        try:
            if day is None:
                return db.execute(
                    "SELECT COUNT(*) FROM attempts WHERE source=?", (source,)
                ).fetchone()[0]
            return db.execute(
                "SELECT COUNT(*) FROM attempts WHERE source=? AND shanghai_day=?",
                (source, day),
            ).fetchone()[0]
        finally:
            db.close()

    def remaining(self, source: str) -> int:
        per_minute, per_day = self._limits(source)
        now = self.clock()
        day = datetime.fromtimestamp(now, SHANGHAI).date().isoformat()
        try:
            db = self._open()
        except (sqlite3.Error, OSError):
            return 0
        try:
            minute = db.execute(
                "SELECT COUNT(*) FROM attempts WHERE source=? AND at_epoch>?",
                (source, now - 60),
            ).fetchone()[0]
            daily = db.execute(
                "SELECT COUNT(*) FROM attempts WHERE source=? AND shanghai_day=?",
                (source, day),
            ).fetchone()[0]
        finally:
            db.close()
        return max(0, min(per_minute - minute, per_day - daily))


# ---------------------------------------------------------------------------
# Process-wide entry point.
# ---------------------------------------------------------------------------
_OVERRIDE: SourceQuotaLedger | None = None
_DEFAULT: dict[str, SourceQuotaLedger] = {}
_DEFAULT_LOCK = threading.Lock()


def set_ledger_for_testing(ledger: SourceQuotaLedger | None) -> None:
    """Install a fake-clock/ephemeral ledger for tests; ``None`` clears it."""

    global _OVERRIDE
    _OVERRIDE = ledger


def _default_ledger() -> SourceQuotaLedger:
    path = default_ledger_path()
    key = str(path)
    with _DEFAULT_LOCK:
        ledger = _DEFAULT.get(key)
        if ledger is None:
            ledger = SourceQuotaLedger(path)
            _DEFAULT[key] = ledger
        return ledger


def reserve_http(source: str, *, ledger: SourceQuotaLedger | None = None) -> None:
    """The single entry every real HTTP transport must call before sending."""

    if ledger is not None:
        ledger.reserve(source)
        return
    if _OVERRIDE is not None:
        _OVERRIDE.reserve(source)
        return
    if os.environ.get(DISABLE_ENV) == "1":
        return
    _default_ledger().reserve(source)
