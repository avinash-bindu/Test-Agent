"""``config.json`` overlaid with the git-ignored ``config.local.json``, read again on every request."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent


def load() -> dict[str, Any]:
    config = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
    local = HERE / "config.local.json"
    if local.exists():
        _merge(config, json.loads(local.read_text(encoding="utf-8")))
    return config


def _merge(base: dict[str, Any], extra: dict[str, Any]) -> None:
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = value


def need(section: dict[str, Any], store: str, *keys: str) -> None:
    """Refuse a store whose named resource the owner has not filled in."""
    missing = [k for k in keys if not section.get(k)]
    if missing:
        raise ValueError(f"store {store!r} is not configured: set {', '.join(missing)} in config.local.json")
