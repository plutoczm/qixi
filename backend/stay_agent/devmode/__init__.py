"""Developer-mode switch.

The user path stays exactly as it is. Developer abilities are opt-in and only
loaded when the open mode resolves to ``developer``. Resolution priority:

1. explicit process option ``XUNQI_OPEN_MODE`` (``user`` / ``developer``);
2. persisted ``runtime/settings.json`` value (default ``user``).

Switching *to* developer still requires a local unlock (``XUNQI_DEV_UNLOCK``);
switching back to user never does.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile

from ..runtime_paths import resolve_runtime_root

OPEN_MODES = ("user", "developer")
DEFAULT_OPEN_MODE = "user"
TRUTHY = frozenset({"1", "true", "yes", "on"})


def settings_path(root: Path) -> Path:
    # S12.36: resolve the runtime root the same way every other state file does,
    # so XUNQI_RUNTIME_DIR isolates the developer open mode too.
    return resolve_runtime_root(root) / "settings.json"


def dev_unlocked(environ=None) -> bool:
    env = os.environ if environ is None else environ
    return str(env.get("XUNQI_DEV_UNLOCK", "")).strip().lower() in TRUTHY


def load_open_mode(root: Path) -> str:
    path = settings_path(root)
    try:
        value = json.loads(path.read_text(encoding="utf-8")).get("open_mode")
    except (OSError, ValueError, AttributeError):
        return DEFAULT_OPEN_MODE
    return value if value in OPEN_MODES else DEFAULT_OPEN_MODE


def save_open_mode(root: Path, open_mode: str) -> None:
    if open_mode not in OPEN_MODES:
        raise ValueError("INVALID_OPEN_MODE")
    path = settings_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    # S12.38: write to a sibling temp file and atomically replace, so a failed or
    # interrupted write keeps the previous open_mode instead of truncating it.
    payload = json.dumps({"open_mode": open_mode})
    fd, temp_name = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    finally:
        if temp_path.exists():
            temp_path.unlink()


def resolve_open_mode(root: Path, environ=None) -> str:
    env = os.environ if environ is None else environ
    override = str(env.get("XUNQI_OPEN_MODE", "")).strip()
    if override in OPEN_MODES:
        return override
    return load_open_mode(root)


def developer_enabled(root: Path, environ=None) -> bool:
    return resolve_open_mode(root, environ) == "developer"
