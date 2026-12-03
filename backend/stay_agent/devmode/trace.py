"""Node-level trace recorder.

Default is :class:`NullRecorder` (no-op, zero behaviour change). Developer mode
swaps in :class:`TraceRecorder`, which keeps a bounded in-memory ring per run and
can flush one run to JSONL. Call sites never branch on the mode; they just call
``record`` / ``span``.
"""
from __future__ import annotations

import contextlib
import contextvars
import json
import re
import threading
import time
from collections import deque
from pathlib import Path

_CURRENT_RUN = contextvars.ContextVar("xunqi_trace_run", default=None)
_MAX_EVENTS = 2000
_PHONE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_SECRET = re.compile(r"sk-[A-Za-z0-9_-]{16,}|Bearer\s+[A-Za-z0-9._-]+", re.IGNORECASE)
_SENSITIVE_KEYS = frozenset(
    {"phone", "mobile", "token", "authorization", "api_key", "apikey",
     "secret", "password", "cookie", "key", "user_inputs"}
)


def _run_label(run_id):
    """Human label for a run id prefix."""
    if run_id.startswith("search:"):
        return "并行搜索"
    if run_id.startswith("conversation:"):
        return "条件理解"
    return "运行"


def redact(value):
    """Scrub secrets/phone numbers and cap string length before storage."""
    if isinstance(value, str):
        return _SECRET.sub("[redacted]", _PHONE.sub("[redacted]", value))[:200]
    if isinstance(value, dict):
        return {
            str(key): "[redacted]" if str(key).lower() in _SENSITIVE_KEYS else redact(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact(item) for item in value]
    return value


class NullRecorder:
    enabled = False

    def start(self, run_id=None, **identity):
        return run_id or "-"

    def record(self, node, phase, **fields):
        return None

    def events(self, run_id=None):
        return []

    def runs(self):
        return []

    def run_summaries(self):
        return []

    def flush(self, path=None):
        return None


class TraceRecorder:
    enabled = True

    #: identity keys copied into a run's metadata so a run can be tied back to
    #: the request/operation that caused it without storing raw content.
    _IDENTITY_FIELDS = ("request_id", "operation_id", "conversation_id")

    def __init__(self, capacity=50, mode_check=None):
        self.capacity = capacity
        #: optional callable; when it returns False the recorder stops adding
        #: new diagnostic runs/events (user mode). ``None`` means always on.
        self.mode_check = mode_check
        self._runs = {}
        self._meta = {}
        self._lock = threading.Lock()
        self._token = None

    def _allowed(self):
        return True if self.mode_check is None else bool(self.mode_check())

    @property
    def enabled(self):
        return self._allowed()

    def start(self, run_id=None, **identity):
        run_id = run_id or f"{int(time.time() * 1000)}"
        if not self._allowed():
            return run_id
        meta = {"started_at": time.time(), "label": _run_label(run_id)}
        for key in self._IDENTITY_FIELDS:
            value = identity.get(key)
            if value is not None:
                meta[key] = redact(value)
        with self._lock:
            self._runs[run_id] = deque(maxlen=_MAX_EVENTS)
            self._meta[run_id] = meta
            while len(self._runs) > self.capacity:
                evicted = next(iter(self._runs))
                self._runs.pop(evicted, None)
                self._meta.pop(evicted, None)
        self._token = _CURRENT_RUN.set(run_id)
        return run_id

    def record(self, node, phase, **fields):
        if not self._allowed():
            return None
        # Only the per-context run id is trusted. A shared "last run" attribute
        # would let one worker thread attribute its events to another task, so we
        # never fall back to a process-global current run here.
        run_id = _CURRENT_RUN.get()
        if run_id is None or run_id not in self._runs:
            return None
        event = redact({"t": round(time.monotonic(), 4), "node": node, "phase": phase, **fields})
        with self._lock:
            self._runs.setdefault(run_id, deque(maxlen=_MAX_EVENTS)).append(event)
        return event

    def events(self, run_id=None):
        run_id = run_id or _CURRENT_RUN.get()
        if run_id is None:
            return []
        with self._lock:
            return list(self._runs.get(run_id, ()))

    def runs(self):
        with self._lock:
            return list(self._runs)

    def run_summaries(self):
        with self._lock:
            items = list(self._runs.items())
            meta = dict(self._meta)
        summaries = []
        for run_id, events in reversed(items):  # newest first
            event_list = list(events)
            status = None
            nodes = []
            place_type = None
            for event in event_list:
                if event.get("node") and event["node"] not in nodes:
                    nodes.append(event["node"])
                if event.get("place_type"):
                    place_type = event["place_type"]
                if "status" in event:
                    status = event["status"]
            summary = {
                "run_id": run_id,
                "label": meta.get(run_id, {}).get("label") or _run_label(run_id),
                "started_at": meta.get(run_id, {}).get("started_at"),
                "event_count": len(event_list),
                "nodes": nodes,
                "status": status or ("done" if event_list else "empty"),
            }
            meta_entry = meta.get(run_id, {})
            for key in self._IDENTITY_FIELDS:
                if meta_entry.get(key) is not None:
                    summary[key] = meta_entry[key]
            if place_type:
                summary["place_type"] = place_type
            summaries.append(summary)
        return summaries

    def flush(self, path=None):
        if path is None:
            return None
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as handle:
            for event in self.events():
                handle.write(json.dumps(event, ensure_ascii=False) + "\n")
        return str(target)


_ACTIVE = NullRecorder()


def get_recorder():
    return _ACTIVE


def set_recorder(recorder):
    global _ACTIVE
    _ACTIVE = recorder
    return _ACTIVE


def start_run(run_id=None, **identity):
    return _ACTIVE.start(run_id, **identity)


def record(node, phase, **fields):
    return _ACTIVE.record(node, phase, **fields)


@contextlib.contextmanager
def span(node, **summary):
    """Record an enter/exit (or error) pair with elapsed milliseconds."""
    if not _ACTIVE.enabled:
        yield
        return
    _ACTIVE.record(node, "enter", **summary)
    started = time.monotonic()
    try:
        yield
    except Exception as error:  # noqa: BLE001 - recorded and re-raised
        _ACTIVE.record(
            node, "error",
            error=type(error).__name__,
            elapsed_ms=round((time.monotonic() - started) * 1000, 1),
        )
        raise
    else:
        _ACTIVE.record(node, "exit", elapsed_ms=round((time.monotonic() - started) * 1000, 1))
