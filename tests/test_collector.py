import json
from datetime import datetime, timedelta, timezone

from btc_news_radar.collector import EXIT_ALL_SOURCES_FAILED, EXIT_OK, run_once
from btc_news_radar import state_store
from conftest import FakeNet, FakeResponse, default_routes, fixture_bytes, ok

T0 = datetime(2026, 12, 12, 6, 0, 0, tzinfo=timezone.utc)
RSS = "https://feeds.example.test/rss.xml"
ATOM = "https://feeds.example.test/atom.xml"


def run(cfg, net, now=T0):
    return run_once(cfg, now=now, client=net.client(cfg.settings.raw["http"]), sleep=net.sleep)


def archive_ids(cfg):
    return [i["item_id"] for i in state_store.load_archive(cfg.archive_path)]


def test_first_run_collects_baseline_flagged_as_backfill(project):
    cfg = project()
    res = run(cfg, FakeNet(default_routes()))
    assert res.exit_code == EXIT_OK and res.report["overall_status"] == "HEALTHY"
    items = state_store.load_archive(cfg.archive_path)
    assert len(items) == 6
    assert all(i["is_backfill"] and i["first_run_baseline"] for i in items)
    assert res.report["new_items_count"] == 6 and res.report["fetched_items_count"] == 6


def test_baseline_is_bounded_to_newest_n_and_rest_not_reported_later(project):
    cfg = project(settings_patch={"collection": {"baseline_items_per_source": 2}})
    net = FakeNet(default_routes())
    run(cfg, net)
    rss_items = [i for i in state_store.load_archive(cfg.archive_path) if i["source"]["source_id"] == "src_rss"]
    assert len(rss_items) == 2
    assert {i["source_item_id"] for i in rss_items} == {"guid-hack-1", "guid-etf-1"}  # newest two by date
    second = run(cfg, net, T0 + timedelta(minutes=15))
    # The older entries were marked "seen" during baseline, so they never appear as new developments.
    assert second.report["new_items_count"] == 0


def test_rerun_against_same_fixture_creates_no_duplicates(project):
    cfg = project()
    net = FakeNet(default_routes())
    run(cfg, net)
    before = archive_ids(cfg)
    second = run(cfg, net, T0 + timedelta(minutes=15))
    assert archive_ids(cfg) == before and len(set(before)) == len(before)
    assert second.report["new_items_count"] == 0
    assert second.report["duplicate_items_count"] == 6


def test_unchanged_cycle_writes_no_persistent_changes(project):
    cfg = project()
    net = FakeNet(default_routes())
    run(cfg, net)
    paths = [cfg.archive_path, cfg.state_path, cfg.validators_path]
    before = [p.read_bytes() for p in paths]
    second = run(cfg, net, T0 + timedelta(minutes=15))
    assert second.report["persistent_state_changed"] is False
    assert [p.read_bytes() for p in paths] == before  # nothing for Git to commit


def test_later_discovery_is_not_backfill(project):
    cfg = project()
    net = FakeNet(default_routes())
    run(cfg, net)
    extra = fixture_bytes("rss_sample.xml").replace(
        b"</channel>", b"<item><title>Brand new development</title><link>https://example.test/new</link>"
                       b"<guid>guid-new</guid><pubDate>Sat, 12 Dec 2026 06:10:00 GMT</pubDate></item></channel>")
    net.routes[RSS] = [ok(extra)]
    res = run(cfg, net, T0 + timedelta(minutes=15))
    assert res.report["new_items_count"] == 1 and res.report["persistent_state_changed"] is True
    new = [i for i in state_store.load_archive(cfg.archive_path) if i["source_item_id"] == "guid-new"][0]
    assert new["is_backfill"] is False and new["first_run_baseline"] is False
    assert new["first_seen_at_utc"] == "2026-12-12T06:15:00Z"
    assert new["published_at_utc"] == "2026-12-12T06:10:00Z"


def test_one_failing_source_does_not_stop_the_others(project):
    cfg = project()
    routes = default_routes()
    routes[RSS] = [FakeResponse(500)]
    res = run(cfg, FakeNet(routes))
    by_id = {r.source_id: r for r in res.records}
    assert by_id["src_rss"].status == "FAILED_HTTP" and by_id["src_rss"].error_message
    assert by_id["src_atom"].status == "HEALTHY" and by_id["src_atom"].new_items == 2
    assert res.report["overall_status"] == "DEGRADED" and res.exit_code == EXIT_OK
    assert res.report["failed_sources_count"] == 1 and res.report["healthy_sources_count"] == 1


def test_all_sources_failing_is_reported_as_failed_with_honest_exit_code(project):
    cfg = project()
    routes = {RSS: [FakeResponse(500)], ATOM: [FakeResponse(403)]}
    res = run(cfg, FakeNet(routes))
    assert res.report["overall_status"] == "FAILED" and res.exit_code == EXIT_ALL_SOURCES_FAILED
    assert res.report["last_successful_cycle_at_utc"] is None
    assert {r.status for r in res.records} == {"FAILED_HTTP", "SOURCE_BLOCKED"}
    status = json.loads((cfg.site_data_dir / "collector_status.json").read_text())
    assert status["overall_status"] == "FAILED" and status["stale_warning"] is True


def test_html_block_page_is_a_source_failure(project):
    cfg = project()
    routes = default_routes()
    routes[ATOM] = [ok(fixture_bytes("blocked_page.html"), **{"Content-Type": "text/html"})]
    res = run(cfg, FakeNet(routes))
    rec = {r.source_id: r for r in res.records}["src_atom"]
    assert rec.status == "SOURCE_BLOCKED" and rec.items_fetched == 0


def test_successful_zero_new_items_is_not_a_failure(project):
    cfg = project()
    net = FakeNet(default_routes())
    run(cfg, net)
    res = run(cfg, net, T0 + timedelta(minutes=15))
    assert res.report["overall_status"] == "HEALTHY" and res.report["failed_sources_count"] == 0
    status = json.loads((cfg.site_data_dir / "collector_status.json").read_text())
    assert status["new_items_count"] == 0 and status["overall_status"] == "HEALTHY"
    assert "not that nothing happened" in status["message"]
    assert status["last_successful_cycle_at_utc"] == "2026-12-12T06:15:00Z"


def test_http_304_is_healthy_unchanged_and_keeps_last_success(project):
    cfg = project()
    routes = default_routes()
    routes[RSS] = [ok(fixture_bytes("rss_sample.xml"), ETag='"v1"')]
    net = FakeNet(routes)
    run(cfg, net)
    assert json.loads(cfg.validators_path.read_text())["validators"]["src_rss"]["etag"] == '"v1"'
    net.routes[RSS] = [FakeResponse(304)]
    res = run(cfg, net, T0 + timedelta(minutes=15))
    rec = {r.source_id: r for r in res.records}["src_rss"]
    assert rec.status == "UNCHANGED_304" and rec.last_success_at_utc == "2026-12-12T06:15:00Z"
    assert res.report["overall_status"] == "HEALTHY"
    sent = [c for c in net.calls if c["url"] == RSS][-1]["headers"]
    assert sent["If-None-Match"] == '"v1"'


def test_failed_source_keeps_previous_last_success_time(project):
    cfg = project()
    net = FakeNet(default_routes())
    run(cfg, net)
    net.routes[RSS] = [FakeResponse(500)]
    res = run(cfg, net, T0 + timedelta(minutes=15))
    rec = {r.source_id: r for r in res.records}["src_rss"]
    assert rec.status == "FAILED_HTTP"
    assert rec.last_success_at_utc == "2026-12-12T06:00:00Z"   # carried over, not reset
    assert rec.last_attempt_at_utc == "2026-12-12T06:15:00Z"


def test_archive_retention_by_age(project):
    cfg = project()
    net = FakeNet(default_routes())
    run(cfg, net)
    assert len(archive_ids(cfg)) == 6
    later = T0 + timedelta(days=100)  # all fixture items now older than 90 days; seen-IDs still remembered
    res = run(cfg, net, later)
    assert archive_ids(cfg) == [] and res.report["new_items_count"] == 0  # pruned, and NOT re-collected


def test_items_older_than_retention_are_not_archived(project):
    cfg = project()
    res = run(cfg, FakeNet(default_routes()), T0 + timedelta(days=100))
    # 4 dated items are older than the window: remembered as seen, but not archived.
    assert res.report["older_than_retention_count"] == 4
    # The 2 undated items cannot be judged old (we never invent dates), so they are kept.
    kept = state_store.load_archive(cfg.archive_path)
    assert len(kept) == 2 and all(i["published_at_utc"] is None for i in kept)


def test_archive_maximum_count_keeps_newest(project):
    cfg = project(settings_patch={"retention": {"archive_max_items": 3}})
    run(cfg, FakeNet(default_routes()))
    items = state_store.load_archive(cfg.archive_path)
    assert len(items) == 3
    stamps = [i["published_at_utc"] or i["first_seen_at_utc"] for i in items]
    assert stamps == sorted(stamps, reverse=True)


def test_categories_are_heuristic_hints_only(project):
    cfg = project()
    run(cfg, FakeNet(default_routes()))
    by_guid = {i["source_item_id"]: i for i in state_store.load_archive(cfg.archive_path)}
    assert "MACRO_POLICY" in by_guid["guid-fomc-1"]["category_candidates"]
    assert "ETF_INSTITUTIONAL" in by_guid["guid-etf-1"]["category_candidates"]
    assert "EXCHANGE_COUNTERPARTY" in by_guid["guid-hack-1"]["category_candidates"]
    assert by_guid["guid-nodate-1"]["category_candidates"] == ["GENERAL_UNCLASSIFIED"]
    forbidden = {"BULLISH", "BEARISH", "BUY", "SELL", "HOLD", "CRITICAL", "HIGH IMPACT"}
    for item in by_guid.values():
        assert item["category_origin"] == "rule_based_heuristic"
        assert not forbidden & {c.upper() for c in item["category_candidates"]}


def test_corrupt_archive_stops_the_run_instead_of_being_overwritten(project):
    import pytest
    cfg = project()
    cfg.archive_path.parent.mkdir(parents=True, exist_ok=True)
    cfg.archive_path.write_text("{ not json", encoding="utf-8")
    with pytest.raises(state_store.StateError):
        run(cfg, FakeNet(default_routes()))
    assert cfg.archive_path.read_text(encoding="utf-8") == "{ not json"


def test_commentary_style_tagging_is_non_destructive_and_respects_overrides():
    from btc_news_radar.categorise import Categoriser
    cf = {
        "drop_terms": ["could", "may", "warns", "price prediction", "ahead of"],
        "decision_maker_overrides": ["powell", "fed chair"],
    }
    cat = Categoriser({}, commentary_filter=cf)
    assert cat.classify_headline_style("Bitcoin Price Prediction: Could BTC Fall?") == (True, ["could", "price prediction"])
    assert cat.classify_headline_style("Powell warns inflation may stay elevated") == (False, ["may", "warns"])
    assert cat.classify_headline_style("CPI report in May 2027 comes in line") == (False, [])
    assert cat.classify_headline_style("Federal Reserve releases FOMC statement") == (False, [])
    assert cat.classify_headline_style(None) == (False, [])


def test_future_dated_item_is_clamped_for_sorting_without_mutating_pub_date():
    from btc_news_radar.collector import sort_items
    future = {
        "item_id": "sha256:" + "1" * 64,
        "published_at_utc": "2027-01-26T07:00:00Z",
        "first_seen_at_utc": "2026-12-27T01:00:00Z",
    }
    recent = {
        "item_id": "sha256:" + "2" * 64,
        "published_at_utc": "2026-12-28T05:00:00Z",
        "first_seen_at_utc": "2026-12-28T05:30:00Z",
    }
    ordered = sort_items([future, recent])
    assert [i["item_id"] for i in ordered] == [recent["item_id"], future["item_id"]]
    assert future["published_at_utc"] == "2027-01-26T07:00:00Z"  # provenance preserved untouched


def test_t3_per_source_cap_protects_t1_and_t2_items(project):
    sources = [
        {"id": "src_t1", "name": "Official", "tier": "T1", "type": "OFFICIAL_RSS",
         "url": "https://feeds.example.test/atom.xml", "enabled": True,
         "category_hints": [], "summary_max_chars": 350},
        {"id": "src_t3", "name": "Discovery", "tier": "T3", "type": "GOOGLE_NEWS_RSS",
         "query": "bitcoin", "enabled": True,
         "category_hints": [], "summary_max_chars": 0},
    ]
    cfg = project(sources=sources, settings_patch={"retention": {"t3_max_items_per_source": 1, "archive_max_items": 10}})
    t3_url = cfg.sources[1].url
    routes = {
        "https://feeds.example.test/atom.xml": [ok(fixture_bytes("atom_sample.xml"), **{"Content-Type": "application/atom+xml"})],
        t3_url: [ok(fixture_bytes("google_news_sample.xml"))],
    }
    run(cfg, FakeNet(routes))
    items = state_store.load_archive(cfg.archive_path)
    t1_items = [i for i in items if i["source"]["source_id"] == "src_t1"]
    t3_items = [i for i in items if i["source"]["source_id"] == "src_t3"]
    assert len(t1_items) == 2   # both T1 items kept untouched
    assert len(t3_items) == 1   # T3 capped to newest 1 item
