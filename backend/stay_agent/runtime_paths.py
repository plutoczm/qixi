"""Single source of truth for the runtime-directory resolution (BE3 / S12.36).

Every piece of *mutable* application state (SQLite stores, the developer open-mode
``settings.json``, the developer ``dev_policy.json`` override, the durable HTTP
quota ledger, checkpoints and the single-instance lock) must resolve beneath the
same runtime directory.  Otherwise setting ``XUNQI_RUNTIME_DIR`` isolates only
part of the application: the database moves but the developer mode and policy
still read and write the personal ``runtime/`` tree.

``resolve_runtime_root`` is deliberately tiny and dependency-free so both
:mod:`stay_agent.app_context` and :mod:`stay_agent.devmode` can import it without
a cycle.  It reads the environment at call time, so a value set by the launcher
(or a test) always wins over the repository default.
"""
from __future__ import annotations

import os
from pathlib import Path


def resolve_runtime_root(root, environ=None) -> Path:
    """Return the runtime directory for this application root.

    Priority: an explicit ``XUNQI_RUNTIME_DIR`` override, else ``<root>/runtime``.
    """

    env = os.environ if environ is None else environ
    override = str(env.get("XUNQI_RUNTIME_DIR", "")).strip()
    if override:
        return Path(override)
    return Path(root) / "runtime"
