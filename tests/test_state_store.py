import json
import os

import pytest

from btc_news_radar import state_store
from btc_news_radar.state_store import StateError, atomic_write_json


def test_atomic_write_produces_valid_json_and_no_temp_files(tmp_path):
    target = tmp_path / "d" / "x.json"
    atomic_write_json(target, {"schema_version": "1.0", "items": [{"t": "é"}]})
    assert json.loads(target.read_text(encoding="utf-8"))["items"][0]["t"] == "é"
    assert [p.name for p in target.parent.iterdir()] == ["x.json"]


def test_failed_write_leaves_existing_file_intact(tmp_path):
    target = tmp_path / "x.json"
    atomic_write_json(target, {"ok": 1})

    class Unserialisable:
        pass

    with pytest.raises(TypeError):
        atomic_write_json(target, {"bad": Unserialisable()})
    assert json.loads(target.read_text()) == {"ok": 1}
    assert [p.name for p in tmp_path.iterdir()] == ["x.json"]  # temp file cleaned up


def test_failed_replace_cleans_up_and_keeps_original(tmp_path, monkeypatch):
    target = tmp_path / "x.json"
    atomic_write_json(target, {"ok": 1})
    monkeypatch.setattr(os, "replace", lambda *a, **k: (_ for _ in ()).throw(OSError("disk")))
    with pytest.raises(OSError):
        atomic_write_json(target, {"ok": 2})
    monkeypatch.undo()
    assert json.loads(target.read_text()) == {"ok": 1}
    assert [p.name for p in tmp_path.iterdir()] == ["x.json"]


def test_corrupt_state_is_fatal_not_silently_reset(tmp_path):
    p = tmp_path / "news_archive.json"
    p.write_text("{ half written", encoding="utf-8")
    with pytest.raises(StateError):
        state_store.load_archive(p)
    p.write_text(json.dumps({"schema_version": "9.9", "items": []}), encoding="utf-8")
    with pytest.raises(StateError):
        state_store.load_archive(p)


def test_missing_files_give_empty_defaults(tmp_path):
    assert state_store.load_archive(tmp_path / "a.json") == []
    assert state_store.load_state(tmp_path / "s.json")["seen"] == {}
    assert state_store.load_validators(tmp_path / "v.json") == {}


def test_roundtrip_and_internal_fields_are_not_persisted(tmp_path):
    p = tmp_path / "a.json"
    state_store.save_archive(p, [{"item_id": "x", "_keys": ["secret-internal"]}])
    data = json.loads(p.read_text())
    assert data["items"] == [{"item_id": "x"}] and data["schema_version"] == "1.0"
    state_store.save_state(tmp_path / "s.json", {"h": "2026-01-01T00:00:00Z"}, ["b", "a"])
    st = state_store.load_state(tmp_path / "s.json")
    assert st["baselined_sources"] == ["a", "b"] and st["seen"] == {"h": "2026-01-01T00:00:00Z"}


def test_output_is_deterministic(tmp_path):
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    state_store.save_state(a, {"x": "2026-01-02T00:00:00Z", "y": "2026-01-01T00:00:00Z"}, ["s"])
    state_store.save_state(b, {"y": "2026-01-01T00:00:00Z", "x": "2026-01-02T00:00:00Z"}, ["s"])
    assert a.read_bytes() == b.read_bytes()  # same content => same bytes => no spurious Git diff
