"""Pre-publication audit: state must stay consistent across INDEPENDENT workflow executions.

Each "execution" below starts from a brand-new directory containing only what a fresh GitHub Actions
checkout would have (config/ and the committed data/) plus the previously *published* health/status JSON
(what the workflow downloads from Pages). No .runtime/ and no other site/data files carry over.
"""
import json
import shutil
from datetime import timedelta

from btc_news_radar import state_store
from btc_news_radar.config import load_config
from conftest import FakeNet, FakeResponse, default_routes, fixture_bytes, ok
from test_collector import RSS, T0, run


def fresh_execution(prev_root, new_root):
    new_root.mkdir(parents=True)
    shutil.copytree(prev_root / "config", new_root / "config")
    if (prev_root / "data").exists():
        shutil.copytree(prev_root / "data", new_root / "data")          # what Git would give us
    (new_root / "site" / "data").mkdir(parents=True)
    for name in ("source_health.json", "collector_status.json"):          # what curl fetches from Pages
        src = prev_root / "site" / "data" / name
        if src.exists():
            shutil.copy(src, new_root / "site" / "data" / name)
    return load_config(new_root)


def feed_with_items(n):
    extra = b"".join(
        f"<item><title>Story number {i} about spot bitcoin etf flows</title><link>https://example.test/s/{i}</link>"
        f"<guid>g-{i}</guid><pubDate>Sat, 12 Dec 2026 0{6 + i % 3}:{i:02d}:00 GMT</pubDate></item>".encode()
        for i in range(n))
    return fixture_bytes("rss_sample.xml").replace(b"</channel>", extra + b"</channel>")


def test_ten_independent_executions_have_no_duplicates_and_no_missing_items(project, tmp_path):
    cfg = project()
    root = cfg.root
    net = FakeNet(default_routes())
    run(cfg, net)                                       # execution 0: baseline
    expected_guids = {i["source_item_id"] for i in state_store.load_archive(cfg.archive_path)}
    for n in range(1, 11):
        net.routes[RSS] = [ok(feed_with_items(n))]       # exactly one new story appears each time
        cfg = fresh_execution(root if n == 1 else tmp_path / f"exec{n - 1}", tmp_path / f"exec{n}")
        res = run(cfg, net, T0 + timedelta(minutes=15 * n))
        assert res.report["new_items_count"] == 1, f"execution {n}"
        expected_guids.add(f"g-{n - 1}")
        items = state_store.load_archive(cfg.archive_path)
        ids = [i["item_id"] for i in items]
        assert len(ids) == len(set(ids)), "duplicate item_id"
        assert {i["source_item_id"] for i in items} == expected_guids, "missing or unexpected records"
    # A final execution with an unchanged feed changes nothing persistent at all.
    last = tmp_path / "exec10"
    cfg = fresh_execution(last, tmp_path / "exec11")
    before = {p.name: p.read_bytes() for p in (cfg.archive_path, cfg.state_path)}
    res = run(cfg, net, T0 + timedelta(minutes=15 * 11))
    assert res.report["new_items_count"] == 0 and res.report["persistent_state_changed"] is False
    assert {p.name: p.read_bytes() for p in (cfg.archive_path, cfg.state_path)} == before


def test_source_health_timestamps_survive_independent_executions(project, tmp_path):
    cfg = project()
    root = cfg.root
    net = FakeNet(default_routes())
    run(cfg, net)                                                   # RSS healthy at T0
    net.routes[RSS] = [FakeResponse(503)]
    cfg2 = fresh_execution(root, tmp_path / "e2")
    res = run(cfg2, net, T0 + timedelta(minutes=15))
    rec = {r.source_id: r for r in res.records}["src_rss"]
    assert rec.status == "FAILED_HTTP" and rec.last_success_at_utc == "2026-12-12T06:00:00Z"
    cfg3 = fresh_execution(tmp_path / "e2", tmp_path / "e3")        # still failing, third independent run
    res = run(cfg3, net, T0 + timedelta(minutes=30))
    rec = {r.source_id: r for r in res.records}["src_rss"]
    assert rec.last_success_at_utc == "2026-12-12T06:00:00Z"        # not reset, not invented
    assert rec.last_attempt_at_utc == "2026-12-12T06:30:00Z"
    status = json.loads((cfg3.site_data_dir / "collector_status.json").read_text())
    assert status["last_successful_cycle_at_utc"] == "2026-12-12T06:30:00Z"   # atom source still succeeded


def test_first_ever_deployment_without_previous_pages_data_is_honest(project, tmp_path):
    """curl of the previous Pages data fails on the very first deployment: health starts empty, never invented."""
    cfg = project()
    net = FakeNet({**default_routes(), RSS: [FakeResponse(500)]})
    res = run(cfg, net)
    rec = {r.source_id: r for r in res.records}["src_rss"]
    assert rec.last_success_at_utc is None and rec.status == "FAILED_HTTP"


def test_corrupt_previous_pages_data_is_ignored_not_fatal(project):
    cfg = project()
    cfg.site_data_dir.mkdir(parents=True, exist_ok=True)
    (cfg.site_data_dir / "source_health.json").write_text("<html>404 Not Found</html>", encoding="utf-8")
    (cfg.site_data_dir / "collector_status.json").write_text("{broken", encoding="utf-8")
    res = run(cfg, FakeNet(default_routes()))
    assert res.report["overall_status"] == "HEALTHY"


def test_429_without_retry_after_uses_bounded_backoff_then_reports_failure(project):
    cfg = project()
    net = FakeNet({**default_routes(), RSS: [FakeResponse(429)]})
    res = run(cfg, net)
    rec = {r.source_id: r for r in res.records}["src_rss"]
    assert rec.status == "FAILED_HTTP" and rec.last_http_status == 429
    assert len([c for c in net.calls if c["url"] == RSS]) == 3        # bounded
    assert all(s <= 20 for s in net.sleeps)                            # never waits unboundedly
    assert {r.source_id: r for r in res.records}["src_atom"].status == "HEALTHY"
