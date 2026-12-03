"""BE3 / S12.39: absolute-TTL expiry, expiry cleanup, and isolated backup/restore.

Only temporary databases are used; the real personal runtime files are never
opened. Verified properties:

* expiry is absolute wall-clock (a read never renews an expired session);
* cleanup removes only expired rows and keeps fresh ones;
* a snapshot taken through SQLite's read-only online backup leaves the source
  untouched, and restoring that snapshot into a separate copy keeps absolute
  expirations — expired evidence is not revived into "fresh" state;
* foreign keys and integrity remain valid after restore.
"""

import sqlite3

import pytest

from stay_agent.conversation_store import ConversationError, ConversationStore
from stay_agent.storage import SessionError, SessionStore


def test_session_expiry_is_absolute_and_not_renewed_by_reads(tmp_path):
    now = [1000.0]
    store = SessionStore(tmp_path / "search.sqlite3", ttl_seconds=100, clock=lambda: now[0])
    store.save("r", {"city": "x"}, [1], [{"id": 1, "name": "A"}])

    now[0] = 1050.0
    assert store.load("r", 1)["city"] == "x"
    assert store.ensure_live("r") == 1100.0

    now[0] = 1101.0
    with pytest.raises(SessionError) as caught:
        store.load("r", 1)
    assert caught.value.code == "SEARCH_EXPIRED"
    with sqlite3.connect(store.path) as db:
        assert db.execute("SELECT count(*) FROM search_sessions").fetchone()[0] == 0


def test_expiry_cleanup_removes_only_expired_rows(tmp_path):
    now = [1000.0]
    store = SessionStore(tmp_path / "search.sqlite3", ttl_seconds=100, clock=lambda: now[0])
    store.save("A", {"city": "a"}, [1], [{"id": 1, "name": "A"}])
    now[0] = 1050.0
    store.save("B", {"city": "b"}, [2], [{"id": 2, "name": "B"}])
    now[0] = 1101.0
    store.save("C", {"city": "c"}, [3], [{"id": 3, "name": "C"}])

    with sqlite3.connect(store.path) as db:
        remaining = {row[0] for row in db.execute("SELECT request_id FROM search_sessions")}
    assert remaining == {"B", "C"}


def test_conversation_expiry_is_absolute(tmp_path):
    now = [0.0]
    store = ConversationStore(tmp_path / "conversations.sqlite3", clock=lambda: now[0])
    ident = store.create()

    now[0] = 1799.0
    assert store.load(ident)["revision"] == 0

    now[0] = 1801.0
    with pytest.raises(ConversationError) as caught:
        store.load(ident)
    assert caught.value.code == "CONVERSATION_EXPIRED"


def _snapshot_readonly(source, destination):
    with sqlite3.connect(f"file:{source.as_posix()}?mode=ro", uri=True, timeout=5) as reader:
        with sqlite3.connect(destination, timeout=5) as writer:
            reader.backup(writer, pages=100, sleep=0.0)


def test_snapshot_is_non_destructive_and_restore_does_not_revive_expired(tmp_path):
    now = [1000.0]
    live_path = tmp_path / "live.sqlite3"
    store = SessionStore(live_path, ttl_seconds=100, clock=lambda: now[0])
    store.save("S", {"city": "x"}, [1], [{"id": 1, "name": "A"}])

    before = live_path.read_bytes()
    snapshot = tmp_path / "backup.sqlite3"
    _snapshot_readonly(live_path, snapshot)
    # SQLite read-only online backup never mutates the live source.
    assert live_path.read_bytes() == before

    # Restore happens only on a separate temporary copy, never the live file.
    restore = tmp_path / "restore.sqlite3"
    restore.write_bytes(snapshot.read_bytes())
    assert restore != live_path

    # Time moves well past the recorded absolute expiration.
    now[0] = 1200.0
    restored = SessionStore(restore, ttl_seconds=100, clock=lambda: now[0])
    with sqlite3.connect(restore) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        # The absolute expiration survived the restore...
        assert db.execute(
            "SELECT expires_at FROM search_sessions WHERE request_id='S'"
        ).fetchone()[0] == 1100.0
    # ...so old evidence is still expired, not revived as fresh.
    with pytest.raises(SessionError) as caught:
        restored.load("S", 1)
    assert caught.value.code == "SEARCH_EXPIRED"


def test_restore_preserves_foreign_keys_and_integrity(tmp_path):
    store = SessionStore(tmp_path / "search.sqlite3")
    store.save("r", {"city": "x"}, [1, 2], [{"id": 1, "name": "A"}, {"id": 2, "name": "B"}])

    snapshot = tmp_path / "backup.sqlite3"
    _snapshot_readonly(store.path, snapshot)
    restore = tmp_path / "restore.sqlite3"
    restore.write_bytes(snapshot.read_bytes())

    with sqlite3.connect(restore) as db:
        db.execute("PRAGMA foreign_keys=ON")
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        # Parent/child relations survive the round-trip.
        assert db.execute("SELECT count(*) FROM hotel_contexts").fetchone()[0] == 2
        db.execute("DELETE FROM search_sessions WHERE request_id='r'")
        assert db.execute("SELECT count(*) FROM hotel_contexts").fetchone()[0] == 0

    # The restored copy is a normal store again and can be queried.
    reopened = SessionStore(restore)
    with pytest.raises(SessionError):
        reopened.load("r", 1)
