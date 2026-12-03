"""Single-instance guard for the local Xunqi server (BE4 / S12.42).

One personal runtime must be controlled by one server process at a time: two
processes writing the same ``runtime/*.sqlite3`` can interleave recovery and
in-flight work. The launchers (``scripts/dev.py`` and ``scripts/tray_server.py``)
acquire this guard *before* importing ``stay_agent.main`` and therefore before
``AppContext.lifespan`` runs ``conversation.recover()`` — protection precedes
recovery, exactly as S12.42 requires.

The guard is a byte-range advisory file lock on ``<runtime>/xunqi-instance.lock``:

* Windows: ``msvcrt.locking(LK_NBLCK)`` (a second open handle, even in the same
  process, cannot lock the same region);
* POSIX: ``fcntl.flock(LOCK_EX | LOCK_NB)`` (a second open file description
  fails with ``EWOULDBLOCK``).

A second launch is *refused* with :class:`SingleInstanceError`; the tray shell
instead reuses the running window via its own named mutex. Importing this module
never opens a socket, loads configuration or touches the database.
"""
from __future__ import annotations

import os
from pathlib import Path


class SingleInstanceError(RuntimeError):
    """Raised when another process already controls this runtime directory."""

    def __init__(self, code: str = "INSTANCE_ALREADY_RUNNING"):
        self.code = code
        super().__init__(code)


def lock_path(runtime_root) -> Path:
    return Path(runtime_root) / "xunqi-instance.lock"


class SingleInstanceGuard:
    """Holds an exclusive advisory lock for the lifetime of one server process."""

    def __init__(self, path):
        self.path = Path(path)
        self._fd = None
        self.acquired = False

    def _lock(self, fd: int) -> None:
        if os.name == "nt":  # pragma: no cover - exercised on Windows hosts
            import msvcrt

            if os.fstat(fd).st_size == 0:
                os.write(fd, b"0")
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(self, fd: int) -> None:
        if os.name == "nt":  # pragma: no cover - exercised on Windows hosts
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_UN)

    def acquire(self) -> "SingleInstanceGuard":
        if self._fd is not None:
            # Already held by this guard (e.g. ensure_single_instance() followed by
            # `with guard:` -> __enter__); re-entry must not double-lock.
            return self
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            self._lock(fd)
        except OSError as error:
            os.close(fd)
            raise SingleInstanceError() from error
        self._fd = fd
        self.acquired = True
        return self

    def release(self) -> None:
        if self._fd is None:
            return
        fd, self._fd = self._fd, None
        try:
            self._unlock(fd)
        finally:
            os.close(fd)
            self.acquired = False

    def __enter__(self) -> "SingleInstanceGuard":
        return self.acquire()

    def __exit__(self, *exc_info) -> bool:
        self.release()
        return False


def ensure_single_instance(runtime_root) -> SingleInstanceGuard:
    """Acquire the guard for ``runtime_root`` or raise :class:`SingleInstanceError`."""
    return SingleInstanceGuard(lock_path(runtime_root)).acquire()
