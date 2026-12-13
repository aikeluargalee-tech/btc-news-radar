import json
from datetime import timedelta

import pytest
from jsonschema import Draft202012Validator

from btc_news_radar.export import PUBLIC_FILES, build_from_disk
from conftest import FakeNet, FakeResponse, REPO_ROOT, default_routes
from test_collector import RSS, T0, run

SCHEMA = json.loads((REPO_ROOT / "docs" / "schemas" / "btc_news_radar_v1.schema.json").read_text(encoding="utf-8"))
DOC_FOR = {"latest_news.json": "latest_news", "news_archive.json": "news_archive",
           "collector_status.json": "collector_status", "source_health.json": "source_health",
           "news_events.json": "news_events"}


def validate(doc, name):
    Draft202012Validator({"$ref": f"#/$defs/{name}", "$defs": SCHEMA["$defs"]}).validate(doc)


def load_public(cfg):
    return {f: json.loads((cfg.site_data_dir / f).read_text(encoding="utf-8")) for f in PUBLIC_FILES}


def test_public_json_conforms_to_documented_schema(project):
    cfg = project()
    run(cfg, FakeNet(default_routes()))
    docs = load_public(cfg)
    assert set(docs) == set(DOC_FOR)
    for fname, doc in docs.items():
        assert doc["schema_version"] == "1.0"
        validate(doc, DOC_FOR[fname])


def test_failed_run_output_also_conforms_and_failed_source_is_listed(project):
    cfg = project()
    routes = default_routes()
    routes[RSS] = [FakeResponse(500)]
    run(cfg, FakeNet(routes))
    docs = load_public(cfg)
    for fname, doc in docs.items():
        validate(doc, DOC_FOR[fname])
    health = {s["source_id"]: s for s in docs["source_health.json"]["sources"]}
    assert set(health) == {"src_rss", "src_atom"}                 # failed source does not disappear
    assert health["src_rss"]["status"] == "FAILED_HTTP" and health["src_rss"]["last_http_status"] == 500


def test_latest_is_capped_sorted_and_timestamps_stay_distinct(project):
    cfg = project(settings_patch={"retention": {"latest_items": 3}})
    run(cfg, FakeNet(default_routes()))
    latest = load_public(cfg)["latest_news.json"]
    assert len(latest["items"]) == 3
    keys = [i["published_at_utc"] or i["first_seen_at_utc"] for i in latest["items"]]
    assert keys == sorted(keys, reverse=True)
    for i in load_public(cfg)["news_archive.json"]["items"]:
        if i["published_at_raw"] is None:
            assert i["published_at_utc"] is None


def test_no_secret_or_internal_fields_leak_into_public_json(project, monkeypatch):
    monkeypatch.setenv("BTC_NEWS_RADAR_CONTACT", "private-contact@example.test")
    cfg = project()
    run(cfg, FakeNet(default_routes()))
    blob = "".join((cfg.site_data_dir / f).read_text(encoding="utf-8") for f in PUBLIC_FILES)
    assert "private-contact" not in blob and "User-Agent" not in blob and "_keys" not in blob


def test_workflow_run_url_only_from_github_environment(project, monkeypatch):
    cfg = project()
    run(cfg, FakeNet(default_routes()))
    assert load_public(cfg)["collector_status.json"]["workflow_run_url"] is None
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/btc-news-radar")
    monkeypatch.setenv("GITHUB_RUN_ID", "123")
    run(cfg, FakeNet(default_routes()), T0 + timedelta(minutes=15))
    assert load_public(cfg)["collector_status.json"]["workflow_run_url"] == \
        "https://github.com/owner/btc-news-radar/actions/runs/123"


def test_build_from_disk_without_a_run_is_honest(project):
    cfg = project()
    docs = build_from_disk(cfg)
    st = docs["collector_status.json"]
    assert st["overall_status"] == "FAILED" and st["last_successful_cycle_at_utc"] is None
    assert st["stale_warning"] is True
    validate(st, "collector_status")
    validate(docs["source_health.json"], "source_health")


def test_build_from_disk_reuses_last_run_report(project):
    cfg = project()
    run(cfg, FakeNet(default_routes()))
    docs = build_from_disk(cfg)
    assert docs["collector_status.json"]["overall_status"] == "HEALTHY"
    assert docs["latest_news.json"]["items"]
