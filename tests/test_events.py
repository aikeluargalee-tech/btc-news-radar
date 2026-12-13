from datetime import datetime, timedelta, timezone

from btc_news_radar import state_store
from btc_news_radar.events import (
    build_and_update_events,
    classify_credibility,
    classify_urgency,
)
from conftest import FakeNet, default_routes
from test_collector import T0, run


def _item(
    item_id: str,
    title: str,
    source_id: str = "gn_test",
    tier: str = "T3",
    categories=None,
    cluster_id=None,
    ts: str = "2026-12-12T06:00:00Z",
    matched_keywords=None,
):
    return {
        "schema_version": "1.0",
        "item_id": item_id,
        "source": {
            "source_id": source_id,
            "name": source_id.upper(),
            "tier": tier,
            "type": "GOOGLE_NEWS_RSS" if tier == "T3" else ("OFFICIAL_RSS" if tier == "T1" else "PUBLISHER_RSS"),
            "feed_url": "https://example.test/feed.xml",
        },
        "source_item_id": item_id,
        "title": title,
        "summary": None,
        "publisher": source_id,
        "author": None,
        "original_url": "https://example.test/article",
        "canonical_url": "https://example.test/article",
        "published_at_raw": ts,
        "published_at_utc": ts,
        "first_seen_at_utc": ts,
        "fetched_at_utc": ts,
        "feed_categories": [],
        "category_candidates": categories or ["GENERAL_UNCLASSIFIED"],
        "matched_keywords": matched_keywords or [],
        "category_origin": "rule_based_heuristic",
        "related_cluster_id": cluster_id,
        "is_backfill": False,
        "first_run_baseline": False,
        "verification_status": "NOT_VERIFIED_BY_COLLECTOR",
        "ai_review_status": "NOT_REVIEWED",
        "parse_status": "PARSED",
    }


def test_urgency_and_credibility_classifications():
    p0_item = _item(
        "sha256:" + "1" * 64,
        "Major custodian halts withdrawals amid insolvency review",
        source_id="coinbase_status",
        tier="T1",
        categories=["EXCHANGE_COUNTERPARTY"],
    )
    assert classify_urgency(p0_item) == "P0_CRITICAL"
    assert classify_credibility("T1", 1) == "T1_OFFICIAL"

    p1_item = _item(
        "sha256:" + "2" * 64,
        "Bitcoin Optech flags consensus vulnerability under active analysis",
        source_id="bitcoin_optech",
        tier="T2",
        categories=["PROTOCOL_QUANTUM_SECURITY"],
    )
    assert classify_urgency(p1_item) == "P1_HIGH"
    assert classify_credibility("T2", 1) == "T2_ESTABLISHED"

    p2_item = _item(
        "sha256:" + "3" * 64,
        "Bitcoin price steady near support",
        source_id="gn_btc_breaking",
        tier="T3",
        categories=["BTC_MARKET"],
    )
    assert classify_urgency(p2_item) == "P2_MONITOR"
    assert classify_credibility("T3", 1) == "T3_DISCOVERY_UNCORROBORATED"

    p3_item = _item(
        "sha256:" + "4" * 64,
        "Unrelated ecosystem conference note",
        source_id="gn_misc",
        tier="T3",
        categories=["GENERAL_UNCLASSIFIED"],
    )
    assert classify_urgency(p3_item) == "P3_INFO"


def test_event_lifecycle_transitions_and_cluster_continuity():
    iid_a = "sha256:" + "a" * 64
    iid_b = "sha256:" + "b" * 64
    base_ts = "2026-12-12T06:00:00Z"

    # Cycle 1: single T3 discovery -> DETECTED
    item_t3 = _item(
        iid_a,
        "Stablecoin issuer warns on reserves after depeg rumor",
        source_id="gn_stablecoin_liquidity",
        tier="T3",
        categories=["STABLECOIN_LIQUIDITY"],
        ts=base_ts,
    )
    events_1 = build_and_update_events([item_t3], [], now=T0)
    assert len(events_1) == 1
    assert events_1[0]["lifecycle_state"] == "DETECTED"
    assert events_1[0]["urgency"] == "P0_CRITICAL"
    assert events_1[0]["credibility_class"] == "T3_DISCOVERY_UNCORROBORATED"
    ev_id = events_1[0]["event_id"]

    # Cycle 2 (after 30m tracking window): same single T3 item promotes to TRACKING
    events_2 = build_and_update_events([item_t3], events_1, now=T0 + timedelta(minutes=30))
    assert len(events_2) == 1
    assert events_2[0]["event_id"] == ev_id
    assert events_2[0]["lifecycle_state"] == "TRACKING"

    # Cycle 3: T2 source joins cluster -> CORROBORATED & same event_id kept
    cid = "cluster:0123456789abcdef"
    item_t3_c = dict(item_t3, related_cluster_id=cid)
    item_t2_c = _item(
        iid_b,
        "CoinDesk confirms stablecoin depeg and redemption halt",
        source_id="coindesk_all",
        tier="T2",
        categories=["STABLECOIN_LIQUIDITY"],
        cluster_id=cid,
        ts="2026-12-12T06:25:00Z",
    )
    events_3 = build_and_update_events([item_t3_c, item_t2_c], events_2, now=T0 + timedelta(minutes=30))
    assert len(events_3) == 1
    assert events_3[0]["event_id"] == ev_id
    assert events_3[0]["lifecycle_state"] == "CORROBORATED"
    assert events_3[0]["credibility_class"] == "T2_ESTABLISHED"
    assert events_3[0]["independent_source_count"] == 2
    assert events_3[0]["first_seen_at_utc"] == base_ts

    # Cycle 4: 49h with no updates -> RESOLVED_QUIET
    events_4 = build_and_update_events(
        [item_t3_c, item_t2_c],
        events_3,
        now=T0 + timedelta(hours=49),
    )
    assert events_4[0]["lifecycle_state"] == "RESOLVED_QUIET"


def test_collector_persists_events_and_skips_unchanged_rewrite(project):
    cfg = project()
    net = FakeNet(default_routes())
    run(cfg, net)
    events = state_store.load_events(cfg.events_state_path)
    assert len(events) >= 1
    before_bytes = cfg.events_state_path.read_bytes()
    second = run(cfg, net, T0 + timedelta(minutes=15))
    assert second.exit_code == 0
    assert second.report["persistent_state_changed"] is False
    assert cfg.events_state_path.read_bytes() == before_bytes
