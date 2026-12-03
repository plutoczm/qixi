"""Configurable workflow policy / DSL (S12.30).

A tiny, validated policy object describes retry, idempotency and degradation
behaviour. The defaults reproduce current behaviour exactly; an invalid config
is rejected before it can affect anything. No policy here executes suppliers,
models or the database.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

from ..runtime_paths import resolve_runtime_root

DEFAULT_POLICY = {
    "retry": {"attempts": 2, "backoff_ms": 0},
    "idempotency": {"capacity": 256, "ttl_s": 300},
    "degradation": {"allow_partial": True},
}

#: group -> field -> (kind, low, high); bool has no bounds.
_SCHEMA = {
    "retry": {"attempts": ("int", 1, 5), "backoff_ms": ("int", 0, 10000)},
    "idempotency": {"capacity": ("int", 1, 10000), "ttl_s": ("int", 0, 3600)},
    "degradation": {"allow_partial": ("bool", None, None)},
}


def _check_field(group, key, value, kind, low, high, errors):
    if kind == "bool":
        if not isinstance(value, bool):
            errors.append(f"wrong_type:{group}.{key}")
        return
    if isinstance(value, bool) or not isinstance(value, int):
        errors.append(f"wrong_type:{group}.{key}")
        return
    if low is not None and value < low:
        errors.append(f"out_of_range:{group}.{key}")
    if high is not None and value > high:
        errors.append(f"out_of_range:{group}.{key}")


def validate_policy(config) -> list[str]:
    """Return a list of problems; empty means the config is valid."""
    if not isinstance(config, dict):
        return ["policy_not_object"]
    errors: list[str] = []
    for group, value in config.items():
        if group not in _SCHEMA:
            errors.append(f"unknown_group:{group}")
            continue
        if not isinstance(value, dict):
            errors.append(f"group_not_object:{group}")
            continue
        for key, item in value.items():
            if key not in _SCHEMA[group]:
                errors.append(f"unknown_key:{group}.{key}")
                continue
            kind, low, high = _SCHEMA[group][key]
            _check_field(group, key, item, kind, low, high, errors)
    return errors


def merge_policy(config=None) -> dict:
    """Return DEFAULT_POLICY deep-merged with a validated override."""
    config = {} if config is None else config
    errors = validate_policy(config)
    if errors:
        raise ValueError(";".join(errors))
    merged = copy.deepcopy(DEFAULT_POLICY)
    for group, value in config.items():
        merged[group].update(value)
    return merged


def load_policy(path):
    """Load a JSON policy document and return the merged effective policy."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return merge_policy(data)


# --- editable policy persisted under runtime/ -----------------------------

def policy_path(root) -> Path:
    # S12.36: the persisted policy override must live in the same isolated
    # runtime directory as the settings, stores and quota ledger.
    return resolve_runtime_root(root) / "dev_policy.json"


def read_override(root) -> dict:
    """Return the persisted override, or {} when absent/invalid."""
    path = policy_path(root)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or validate_policy(data):
        return {}
    return data


def load_effective(root) -> dict:
    """DEFAULT_POLICY deep-merged with the persisted override (if any)."""
    return merge_policy(read_override(root))


def save_override(root, patch: dict) -> dict:
    """Validate and persist a (possibly partial) override; return effective policy."""
    if not isinstance(patch, dict) or not patch:
        raise ValueError("empty_policy")
    errors = validate_policy(patch)
    if errors:
        raise ValueError(";".join(errors))
    merged = read_override(root)
    for group, values in patch.items():
        merged.setdefault(group, {}).update(values)
    errors = validate_policy(merged)
    if errors:
        raise ValueError(";".join(errors))
    path = policy_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)
    return merge_policy(merged)


def reset_override(root) -> dict:
    path = policy_path(root)
    if path.exists():
        path.unlink()
    return merge_policy()


def describe(root) -> dict:
    """Read-only view for the developer console (default + effective + source)."""
    return {
        "default": copy.deepcopy(DEFAULT_POLICY),
        "effective": load_effective(root),
        "source": "file" if policy_path(root).exists() else "default",
        "editable": True,
    }
