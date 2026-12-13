from btc_news_radar.config import validate_sources
from btc_news_radar.deduplicate import (assign_clusters, is_duplicate, prune_seen, register_keys,
                                        title_tokens)
from btc_news_radar.feed_parser import parse_feed
from btc_news_radar.normalise import build_item, dedup_keys, parse_iso_z
from conftest import TEST_SOURCES, fixture_bytes

SRC = validate_sources({"schema_version": "1.0", "sources": TEST_SOURCES})[0]


def test_key_priority_guid_then_url_then_title():
    assert dedup_keys("s", "g1", "https://a.test/x", "T")[0].startswith("guid|s|g1")
    assert dedup_keys("s", None, "https://a.test/x", "T") == ["url|https://a.test/x"]
    assert dedup_keys("s", None, None, "  Some   Title ") == ["title|s|some title"]
    assert dedup_keys("s", None, None, None) == []


def test_exact_duplicates_detected_via_any_key():
    seen = {}
    register_keys(["guid|s|1", "url|https://a.test/x"], seen, "2026-12-12T00:00:00Z")
    assert is_duplicate(["guid|s|1"], seen)
    assert is_duplicate(["guid|s|OTHER", "url|https://a.test/x"], seen)  # same URL, new GUID
    assert not is_duplicate(["guid|s|2", "url|https://a.test/y"], seen)


def test_prune_seen_by_age_and_size():
    now = parse_iso_z("2026-12-12T00:00:00Z")
    seen = {"a": "2026-01-01T00:00:00Z", "b": "2026-12-01T00:00:00Z", "c": "2026-12-10T00:00:00Z"}
    assert set(prune_seen(seen, now, 120, 100)) == {"b", "c"}
    assert set(prune_seen(seen, now, 400, 2)) == {"b", "c"}  # size guard keeps newest


def test_similar_stories_from_different_publishers_are_both_retained_and_clustered():
    p = parse_feed(fixture_bytes("google_news_sample.xml"))
    items = [build_item(e, SRC, 0, "t", "t", False, False) for e in p.entries]
    assert len(items) == 3 and len({i["item_id"] for i in items}) == 3  # nothing deleted
    assign_clusters(items, [], min_tokens=5, min_jaccard=0.8, lookback=100)
    assert items[0]["related_cluster_id"] is not None
    assert items[0]["related_cluster_id"] == items[1]["related_cluster_id"]
    assert items[2]["related_cluster_id"] is None  # unrelated story


def test_clustering_ignores_short_titles():
    a = {"title": "Bitcoin up", "publisher": None, "related_cluster_id": None}
    b = {"title": "Bitcoin up", "publisher": None, "related_cluster_id": None}
    assign_clusters([a], [b], min_tokens=5, min_jaccard=0.8, lookback=10)
    assert a["related_cluster_id"] is None


def test_google_news_publisher_suffix_is_ignored_for_matching():
    assert title_tokens("Big news today now - Example Wire", "Example Wire") == title_tokens("Big news today now")
