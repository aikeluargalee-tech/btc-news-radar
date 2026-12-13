"""Persistent JSON state: safe atomic writes and integrity-checked loading."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from btc_news_radar import SCHEMA_VERSION


class StateError(Exception):
    """Persistent state is unreadable or inconsistent. Fatal: never overwrite what we cannot read."""


def dumps(data) -> str:
    return json.dumps(data, indent=1, ensure_ascii=False) + "\n"


def atomic_write_json(path: Path, data) -> None:
    """Write to a temp file in the same directory, flush, validate by re-reading, then replace."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = dumps(data)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        with open(tmp_name, "r", encoding="utf-8") as fh:
            json.load(fh)  # validate before replacing the real file
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _load(path: Path, required: dict, default):
    path = Path(path)
    if not path.exists():
        return default
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        raise StateError(f"Cannot read {path.name}: {exc}") from exc
    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
        raise StateError(f"{path.name}: unsupported or missing schema_version")
    for key, typ in required.items():
        if not isinstance(data.get(key), typ):
            raise StateError(f"{path.name}: field '{key}' missing or wrong type")
    return data


def load_archive(path: Path) -> list[dict]:
    data = _load(path, {"items": list}, {"items": []})
    return data["items"]


def load_state(path: Path) -> dict:
    return _load(path, {"seen": dict, "baselined_sources": list},
                 {"schema_version": SCHEMA_VERSION, "seen": {}, "baselined_sources": []})


def load_validators(path: Path) -> dict:
    return _load(path, {"validators": dict}, {"schema_version": SCHEMA_VERSION, "validators": {}})["validators"]


def load_events(path: Path) -> list[dict]:
    return _load(path, {"events": list}, {"schema_version": SCHEMA_VERSION, "events": []})["events"]


def save_archive(path: Path, items: list[dict]) -> None:
    clean = [{k: v for k, v in it.items() if not k.startswith("_")} for it in items]
    atomic_write_json(path, {"schema_version": SCHEMA_VERSION, "items": clean})


def save_state(path: Path, seen: dict, baselined: list[str]) -> None:
    ordered = dict(sorted(seen.items(), key=lambda kv: (kv[1], kv[0])))
    atomic_write_json(path, {"schema_version": SCHEMA_VERSION, "baselined_sources": sorted(baselined), "seen": ordered})


def save_validators(path: Path, validators: dict) -> None:
    atomic_write_json(path, {"schema_version": SCHEMA_VERSION, "validators": dict(sorted(validators.items()))})


def save_events(path: Path, events: list[dict]) -> None:
    atomic_write_json(path, {"schema_version": SCHEMA_VERSION, "events": events})
