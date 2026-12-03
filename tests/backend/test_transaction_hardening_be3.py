"""BE3 / S12.38: atomic writes and bounded lock-conflict handling.

Uses only temporary databases. Verifies that:

* transient SQLite lock/storage errors are retried a bounded number of times and
  then surfaced as a local ``SessionError("STATE_UNAVAILABLE")`` — never as a
  supplier failure;
* non-transient SQLite errors are not swallowed;
* a failed membership replacement rolls back fully (no half-written state);
* concurrent updates leave a complete, self-consistent membership set;
* a failed config write keeps the previous ``open_mode`` value.
"""

from contextlib import contextmanager
import sqlite3
import threading

import pytest

from stay_agent import devmode
from stay_agent.conversation_store import ConversationStore
from stay_agent.service import SourceFailure
from stay_agent.storage import WRITE_ATTEMPTS, SessionError, SessionStore


def flaky_connect(store, failures):
    original = store._connect
    state = {"calls": 0}

    @contextmanager
    def connect():
        state["calls"] += 1
        if state["calls"] <= failures:
            raise sqlite3.OperationalError("database is locked")
        with original() as value:
            yield value

    store._connect = connect
    return state


def broken_connect(store, message):
    @contextmanager
    def connect():
        raise sqlite3.OperationalError(message)

    store._connect = connect


def test_transient_write_lock_is_retried_and_succeeds(tmp_path):
    store = SessionStore(tmp_path / "search.sqlite3")
    state = flaky_connect(store, failures=2)

    store.save("r", {"city": "x"}, [1], [{"id": 1, "name": "A"}])

    assert state["calls"] == 3
    assert store.load("r", 1)["city"] == "x"


def test_retry_is_bounded_and_becomes_state_unavailable(tmp_path):
    store = SessionStore(tmp_path / "search.sqlite3")
    state = flaky_connect(store, failures=99)

    with pytest.raises(SessionError) as caught:
        store.save("r", {"city": "x"}, [1], [])

    assert caught.value.code == "STATE_UNAVAILABLE"
    assert state["calls"] == WRITE_ATTEMPTS
    # A local state failure is never a supplier failure.
    assert not issubclass(SessionError, SourceFailure)
    assert not issubclass(SourceFailure, SessionError)


def test_non_transient_error_is_not_hidden(tmp_path):
    store = SessionStore(tmp_path / "search.sqlite3")
    broken_connect(store, "no such table: search_sessions")

    with pytest.raises(sqlite3.OperationalError):
        store.save("r", {"city": "x"}, [1], [])


def test_failed_membership_replace_rolls_back_completely(tmp_path):
    store = SessionStore(tmp_path / "search.sqlite3")
    store.save("r", {"city": "x"}, [1, 2], [{"id": 1, "name": "A"}, {"id": 2, "name": "B"}])

    bad_metadata = [{"id": 1, "name": "A"}, {"id": 2, "name": "B"}, {"id": 3}]
    with pytest.raises(KeyError):
        store.replace_membership("r", [1, 2, 3], bad_metadata)

    # The DELETE+INSERT must be one transaction: nothing was half-applied.
    _context, members = store.list_hotels("r")
    assert {m["id"] for m in members} == {1, 2}
    with sqlite3.connect(store.path) as db:
        stored = db.execute(
            "SELECT hotel_ids_json FROM search_sessions WHERE request_id='r'"
        ).fetchone()[0]
        assert stored == "[1, 2]"


def test_concurrent_membership_updates_stay_consistent(tmp_path):
    store = SessionStore(tmp_path / "search.sqlite3")
    store.save("r", {"city": "x"}, [1, 2], [{"id": 1, "name": "A"}, {"id": 2, "name": "B"}])
    barrier = threading.Barrier(2)
    errors = []

    def worker(ids, metadata):
        barrier.wait()
        try:
            store.replace_membership("r", ids, metadata)
        except (SessionError, sqlite3.OperationalError) as error:  # pragma: no cover - timing
            errors.append(error)

    meta_a = [{"id": 1, "name": "A"}, {"id": 2, "name": "B"}]
    meta_b = [{"id": 2, "name": "B"}, {"id": 3, "name": "C"}]
    threads = [
        threading.Thread(target=worker, args=([1, 2], meta_a)),
        threading.Thread(target=worker, args=([2, 3], meta_b)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    _context, members = store.list_hotels("r")
    final = {m["id"] for m in members}
    # Whichever write won, the membership is one complete set, never mixed.
    assert final in ({1, 2}, {2, 3})


def test_concurrent_conversation_creates_are_not_corrupted(tmp_path):
    store = ConversationStore(tmp_path / "conversations.sqlite3")
    barrier = threading.Barrier(4)
    results = []
    lock = threading.Lock()

    def create():
        barrier.wait()
        ident = store.create()
        with lock:
            results.append(ident)

    threads = [threading.Thread(target=create) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(results) == 4
    assert len(set(results)) == 4
    with sqlite3.connect(store.path) as db:
        assert db.execute("SELECT count(*) FROM conversations").fetchone()[0] == 4


def test_failed_config_write_keeps_previous_value(tmp_path):
    root = tmp_path
    devmode.save_open_mode(root, "user")
    assert devmode.load_open_mode(root) == "user"

    def boom(_src, _dst):
        raise OSError("disk full")

    original_replace = devmode.os.replace
    devmode.os.replace = boom
    try:
        with pytest.raises(OSError):
            devmode.save_open_mode(root, "developer")
    finally:
        devmode.os.replace = original_replace

    # The old value survives and no temporary file is left behind.
    assert devmode.load_open_mode(root) == "user"
    leftovers = list((root / "runtime").glob("settings.json.*.tmp"))
    assert leftovers == []
