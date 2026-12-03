"""Single-instance guard for the personal runtime (BE4 / S12.42).

A second server must be refused *before* it would touch the SQLite files, and the
lock must be released on normal exit and on error so the next launch succeeds.
"""
import pytest

from stay_agent.single_instance import (
    SingleInstanceError,
    ensure_single_instance,
    lock_path,
)


def test_second_acquire_is_refused_and_reacquire_after_release(tmp_path):
    guard = ensure_single_instance(tmp_path)
    try:
        assert guard.acquired is True
        with pytest.raises(SingleInstanceError) as excinfo:
            ensure_single_instance(tmp_path)
        assert excinfo.value.code == "INSTANCE_ALREADY_RUNNING"
    finally:
        guard.release()
    assert guard.acquired is False
    again = ensure_single_instance(tmp_path)
    try:
        assert again.acquired is True
    finally:
        again.release()


def test_lock_file_lives_inside_runtime_dir(tmp_path):
    guard = ensure_single_instance(tmp_path)
    try:
        assert lock_path(tmp_path).is_file()
        assert lock_path(tmp_path).parent == tmp_path
    finally:
        guard.release()


def test_context_manager_releases_after_error(tmp_path):
    with pytest.raises(RuntimeError):
        with ensure_single_instance(tmp_path):
            raise RuntimeError("boom")
    # If the error path had leaked the lock, this would raise SingleInstanceError.
    probe = ensure_single_instance(tmp_path)
    probe.release()


def test_protection_happens_before_recovery(tmp_path):
    """A second startup must be refused BEFORE it could run conversation.recover()."""
    order = []
    guard = ensure_single_instance(tmp_path)
    order.append("guard")

    def second_server_startup():
        ensure_single_instance(tmp_path)  # must raise here...
        order.append("recover")           # ...so recover() never runs

    with pytest.raises(SingleInstanceError):
        second_server_startup()
    assert order == ["guard"]
    guard.release()


def test_independent_runtimes_do_not_block_each_other(tmp_path):
    first = ensure_single_instance(tmp_path / "a")
    second = ensure_single_instance(tmp_path / "b")
    try:
        assert first.acquired and second.acquired
    finally:
        first.release()
        second.release()
