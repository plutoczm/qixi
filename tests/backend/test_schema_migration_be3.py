"""BE3 / S12.37: schema version, migration, constraints and query indexes.

These tests only use temporary databases. They exercise the real store classes
(no external HTTP or provider CLI) and assert that:

* fresh stores carry the expected logical version, tables, foreign keys and
  unique constraints;
* a v0 / v1 fixture upgrades to the current version, idempotently, and a v1
  fixture is backed up before the upgrade;
* unsupported versions are rejected;
* the absolute-expiry cleanup queries use an index (EXPLAIN QUERY PLAN);
* the persisted columns stay minimal (no price / raw model text).
"""

import sqlite3

import pytest

from stay_agent.conversation_store import ConversationError, ConversationStore
from stay_agent.storage import SessionError, SessionStore

SEARCH_SESSIONS = ("request_id", "created_at", "expires_at", "context_json", "hotel_ids_json")
HOTEL_CONTEXTS = ("request_id", "hotel_id", "name", "address")
CONVERSATIONS = ("id", "revision", "generation", "client_sequence", "draft", "expires")
OPERATIONS = (
    "id", "conversation_id", "sequence", "generation", "base_revision",
    "fingerprint", "provider", "model", "status", "error_code",
)
FORBIDDEN_FRAGMENTS = ("price", "quote", "raw", "prompt", "completion", "response")


def columns(db, table):
    return tuple(row[1] for row in db.execute(f"PRAGMA table_info({table})"))


def index_names(db, table):
    return {row[1] for row in db.execute(f"PRAGMA index_list({table})")}


def plan_text(db, sql, params=()):
    rows = db.execute("EXPLAIN QUERY PLAN " + sql, params).fetchall()
    return " ".join(str(row[-1]) for row in rows)


def make_v1_search_fixture(path):
    db = sqlite3.connect(path)
    try:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute(
            "CREATE TABLE search_sessions (request_id TEXT PRIMARY KEY, created_at REAL NOT NULL, "
            "expires_at REAL NOT NULL, context_json TEXT NOT NULL, hotel_ids_json TEXT NOT NULL)"
        )
        db.execute(
            "CREATE TABLE hotel_contexts (request_id TEXT NOT NULL, hotel_id INTEGER NOT NULL, "
            "name TEXT NOT NULL, address TEXT, PRIMARY KEY(request_id, hotel_id), "
            "FOREIGN KEY(request_id) REFERENCES search_sessions(request_id) ON DELETE CASCADE)"
        )
        db.execute(
            "INSERT INTO search_sessions VALUES ('keep', 0, 9e12, '{\"city\": \"x\"}', '[1]')"
        )
        db.execute("INSERT INTO hotel_contexts VALUES ('keep', 1, 'A', NULL)")
        db.execute("PRAGMA user_version=1")
        db.commit()
    finally:
        db.close()


def test_fresh_session_store_has_version_schema_and_expiry_index(tmp_path):
    store = SessionStore(tmp_path / "search.sqlite3")
    assert store.path.is_file()
    with sqlite3.connect(store.path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 2
        assert columns(db, "search_sessions") == SEARCH_SESSIONS
        assert columns(db, "hotel_contexts") == HOTEL_CONTEXTS
        assert "idx_search_sessions_expires" in index_names(db, "search_sessions")
        # The expiry cleanup must be index-driven, not a table scan.
        assert "idx_search_sessions_expires" in plan_text(
            db, "DELETE FROM search_sessions WHERE expires_at <= ?", (0,)
        )


def test_fresh_conversation_store_has_version_schema_and_indexes(tmp_path):
    store = ConversationStore(tmp_path / "conversations.sqlite3")
    with sqlite3.connect(store.path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 1
        assert columns(db, "conversations") == CONVERSATIONS
        assert columns(db, "operations") == OPERATIONS
        names = index_names(db, "operations")
        assert "idx_operations_conversation_status" in names
        assert "idx_conversations_expires" in index_names(db, "conversations")
        assert "idx_conversations_expires" in plan_text(
            db, "DELETE FROM conversations WHERE expires <= ?", (0,)
        )


def test_v1_fixture_is_backed_up_and_upgraded_in_place(tmp_path):
    path = tmp_path / "old.sqlite3"
    make_v1_search_fixture(path)

    SessionStore(path)

    backups = list(tmp_path.glob("old.v1-backup-*.sqlite3"))
    assert len(backups) == 1, "a v1 database must be backed up before upgrading"
    with sqlite3.connect(path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 2
        assert "idx_search_sessions_expires" in index_names(db, "search_sessions")
        # Existing minimal session data survives the upgrade untouched.
        keep = db.execute(
            "SELECT context_json, hotel_ids_json FROM search_sessions WHERE request_id='keep'"
        ).fetchone()
        assert keep == ('{"city": "x"}', "[1]")


def test_reopening_is_idempotent_and_preserves_rows(tmp_path):
    path = tmp_path / "search.sqlite3"
    first = SessionStore(path)
    first.save("r1", {"city": "sh"}, [7], [{"id": 7, "name": "H7"}])
    # Re-open the same file repeatedly: migration/index creation must be safe.
    for _ in range(3):
        SessionStore(path)
    with sqlite3.connect(path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 2
        assert db.execute("SELECT count(*) FROM search_sessions").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM hotel_contexts").fetchone()[0] == 1


def test_unsupported_versions_are_rejected(tmp_path):
    search = tmp_path / "search.sqlite3"
    with sqlite3.connect(search) as db:
        db.execute("PRAGMA user_version=9")
    with pytest.raises(SessionError) as caught:
        SessionStore(search)
    assert caught.value.code == "UNSUPPORTED_DATABASE_VERSION"

    conv = tmp_path / "conversations.sqlite3"
    with sqlite3.connect(conv) as db:
        db.execute("PRAGMA user_version=5")
    with pytest.raises(ConversationError) as caught:
        ConversationStore(conv)
    assert caught.value.code == "UNSUPPORTED_CONVERSATION_DATABASE"


def test_foreign_key_and_unique_constraints_are_enforced(tmp_path):
    store = SessionStore(tmp_path / "search.sqlite3")
    store.save("r", {"city": "x"}, [1], [{"id": 1, "name": "A"}])
    with sqlite3.connect(store.path) as db:
        db.execute("PRAGMA foreign_keys=ON")
        fks = db.execute("PRAGMA foreign_key_list(hotel_contexts)").fetchall()
        assert any(row[2] == "search_sessions" and row[6].upper() == "CASCADE" for row in fks)
        # No child may exist without a parent.
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO hotel_contexts VALUES ('ghost', 1, 'X', NULL)")
        # Deleting the parent cascades to the child rows.
        db.execute("DELETE FROM search_sessions WHERE request_id='r'")
        assert db.execute(
            "SELECT count(*) FROM hotel_contexts WHERE request_id='r'"
        ).fetchone()[0] == 0
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []

    conv_store = ConversationStore(tmp_path / "conversations.sqlite3")
    ident = conv_store.create()
    with sqlite3.connect(conv_store.path) as db:
        unique_pairs = []
        for name in index_names(db, "operations"):
            info = db.execute(f"PRAGMA index_info({name})").fetchall()
            cols = tuple(row[2] for row in info)
            listing = {row[1]: row[2] for row in db.execute(f"PRAGMA index_list(operations)")}
            if listing.get(name) == 1 and set(cols) == {"conversation_id", "sequence"}:
                unique_pairs.append(cols)
        assert unique_pairs, "operations must keep a UNIQUE(conversation_id, sequence)"
    assert ident


def test_persisted_columns_stay_minimal_no_price_or_raw_text(tmp_path):
    SessionStore(tmp_path / "search.sqlite3")
    ConversationStore(tmp_path / "conversations.sqlite3")
    with sqlite3.connect(tmp_path / "search.sqlite3") as db:
        found = columns(db, "search_sessions") + columns(db, "hotel_contexts")
    with sqlite3.connect(tmp_path / "conversations.sqlite3") as db:
        found += columns(db, "conversations") + columns(db, "operations")
    lowered = " ".join(found).lower()
    for fragment in FORBIDDEN_FRAGMENTS:
        assert fragment not in lowered, f"no {fragment!r} column may be persisted"
