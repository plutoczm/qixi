"""Fault-branch hardening: idempotent replay, node retry, compensation (S12.29).

``NodeRunner`` executes an ordered list of named steps with:

* per-node retry following the configured policy;
* operation-key idempotency (a repeated key returns the cached result without
  re-running the steps);
* a compensation ledger that records reverse-order compensations for steps that
  already succeeded when a later step fails terminally.

It is a self-contained reliability layer: it never calls suppliers, models or
the database. Existing fencing and partial-degradation semantics are preserved
because step functions keep their own behaviour and ``state`` is passed through
untouched.
"""
from __future__ import annotations

import json
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field, replace

from .policy import merge_policy

_MISSING = object()


class RunConflict(RuntimeError):
    """Raised when the same operation key is reused with different parameters.

    This mirrors the formal entry's ``OPERATION_CONFLICT``: an idempotency key
    identifies *one* operation, so reusing it for a different payload is a caller
    bug, never a silent second execution.
    """

    def __init__(self, code: str = "RUN_KEY_CONFLICT"):
        self.code = code
        super().__init__(code)


@dataclass
class _Inflight:
    """One run currently executing for a key, shared with waiting callers."""

    signature: str
    done: threading.Event = field(default_factory=threading.Event)


@dataclass
class RunResult:
    ok: bool
    state: dict = field(default_factory=dict)
    steps: list = field(default_factory=list)
    retries: int = 0
    compensations: list = field(default_factory=list)
    replayed: bool = False
    error: str | None = None
    #: identity of the operation this result belongs to; excluded from equality
    #: and from ``summary`` because it is bookkeeping, not an output.
    signature: str | None = field(default=None, compare=False)

    def summary(self) -> dict:
        return {
            "ok": self.ok,
            "steps": list(self.steps),
            "retries": self.retries,
            "compensations": list(self.compensations),
            "replayed": self.replayed,
            "error": self.error,
        }


class IdempotencyStore:
    """Bounded LRU cache keyed by operation key."""

    def __init__(self, capacity=256):
        self.capacity = capacity
        self._data: "OrderedDict[str, RunResult]" = OrderedDict()

    def replay(self, key):
        if key in self._data:
            self._data.move_to_end(key)
            return self._data[key]
        return _MISSING

    def remember(self, key, result):
        self._data[key] = result
        self._data.move_to_end(key)
        while len(self._data) > self.capacity:
            self._data.popitem(last=False)


class CompensationLedger:
    def __init__(self):
        self.entries: list[dict] = []

    def record(self, node, error, action="compensate"):
        self.entries.append({"node": node, "error": error, "action": action})
        return self.entries[-1]


def _signature(steps, params) -> str:
    """Stable identity of one operation: its step names plus caller parameters."""
    names = [str(name) for name, _ in steps]
    try:
        frozen = json.dumps(params, sort_keys=True, ensure_ascii=False, default=repr)
    except (TypeError, ValueError):
        frozen = repr(params)
    return json.dumps({"steps": names, "params": frozen}, ensure_ascii=False, sort_keys=True)


class NodeRunner:
    def __init__(self, policy=None, store=None):
        self.policy = merge_policy(policy or {})
        self.store = store or IdempotencyStore(self.policy["idempotency"]["capacity"])
        self.ledger = CompensationLedger()
        # S12.40: serialise same-key execution.  The cache lookup, the in-flight
        # registration and the final publish all happen under ``_guard``, so two
        # concurrent callers with the same key cannot both miss the cache and run
        # the steps twice.
        self._guard = threading.Lock()
        self._inflight: "dict[str, _Inflight]" = {}

    def run(self, run_key, steps, *, state=None, params=None):
        signature = _signature(steps, params)
        while True:
            with self._guard:
                cached = self.store.replay(run_key)
                if cached is not _MISSING:
                    # Same key, different parameters is a caller conflict, just
                    # like the formal entry's OPERATION_CONFLICT.
                    if cached.signature is not None and cached.signature != signature:
                        raise RunConflict("RUN_KEY_CONFLICT")
                    return replace(cached, replayed=True)
                ticket = self._inflight.get(run_key)
                if ticket is None:
                    ticket = _Inflight(signature)
                    self._inflight[run_key] = ticket
                    leader = True
                else:
                    if ticket.signature != signature:
                        raise RunConflict("RUN_KEY_CONFLICT")
                    leader = False
            if not leader:
                # A same-key run is already executing.  Wait for it, then loop:
                # the leader publishes its terminal result, so the replay branch
                # above returns it without re-running any step.
                ticket.done.wait()
                continue
            try:
                result = self._execute(steps, state)
            except BaseException:
                with self._guard:
                    self._inflight.pop(run_key, None)
                    ticket.done.set()
                raise
            with self._guard:
                # Cache the terminal result (success or exhausted-failure) so a
                # repeated key — whether it arrived concurrently or later — never
                # re-runs the steps or repeats their external side effects.
                result = replace(result, signature=signature)
                self.store.remember(run_key, result)
                self._inflight.pop(run_key, None)
                ticket.done.set()
            return result

    def _execute(self, steps, state):
        current = dict(state or {})
        completed: list[str] = []
        retries = 0
        attempts = self.policy["retry"]["attempts"]
        backoff = self.policy["retry"]["backoff_ms"] / 1000.0

        for name, fn in steps:
            last_error = None
            for attempt in range(1, attempts + 1):
                try:
                    produced = fn(current)
                    if produced is not None:
                        current = produced
                    completed.append(name)
                    break
                except Exception as error:  # noqa: BLE001 - reliability layer
                    last_error = error
                    if attempt < attempts:
                        retries += 1
                        if backoff:
                            time.sleep(backoff)
                    else:
                        compensations = []
                        for node in reversed(completed):
                            self.ledger.record(node, type(last_error).__name__)
                            compensations.append(node)
                        return RunResult(
                            ok=False, state=current, steps=completed, retries=retries,
                            compensations=compensations,
                            error=f"{name}:{type(last_error).__name__}",
                        )

        return RunResult(ok=True, state=current, steps=completed,
                         retries=retries, compensations=[])
