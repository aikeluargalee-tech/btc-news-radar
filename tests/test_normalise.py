from btc_news_radar.feed_parser import parse_feed
from btc_news_radar.normalise import (build_item, canonicalise_url, clean_text, parse_pub_date)
from conftest import TEST_SOURCES, fixture_bytes
from btc_news_radar.config import validate_sources

SRC = validate_sources({"schema_version": "1.0", "sources": TEST_SOURCES})[0]


def _items():
    p = parse_feed(fixture_bytes("rss_sample.xml"))
    return [build_item(e, SRC, 350, "2026-12-12T06:00:00Z", "2026-12-12T06:00:00Z", False, False) for e in p.entries]


def test_missing_publication_date_stays_null():
    item = _items()[2]
    assert item["published_at_raw"] is None
    assert item["published_at_utc"] is None
    assert item["first_seen_at_utc"] == "2026-12-12T06:00:00Z"  # distinct field, never substituted


def test_timezone_aware_dates_convert_to_utc():
    items = _items()
    assert items[0]["published_at_utc"] == "2026-12-11T00:00:00Z"   # 19:00 -0500
    assert items[1]["published_at_utc"] == "2026-12-11T08:30:00Z"   # GMT
    assert items[3]["published_at_utc"] == "2026-12-11T17:00:00Z"   # 01:00 +0800
    assert parse_pub_date("2026-12-11T10:00:00+08:00", None) == "2026-12-11T02:00:00Z"
    assert parse_pub_date("2026-12-11T10:00:00Z", None) == "2026-12-11T10:00:00Z"


def test_naive_unparseable_dates_are_null():
    assert parse_pub_date("not a date", None) is None
    assert parse_pub_date("2026-12-11 10:00:00", None) is None  # no timezone: unsafe to guess


def test_stable_item_ids_across_repeated_fetches():
    a, b = _items(), _items()
    assert [i["item_id"] for i in a] == [i["item_id"] for i in b]
    assert len({i["item_id"] for i in a}) == 4
    assert all(i["item_id"].startswith("sha256:") for i in a)


def test_url_canonicalisation():
    url = "https://Example.TEST/Path/Item?utm_source=x&id=42&fbclid=abc&gclid=1&utm_campaign=y#frag"
    assert canonicalise_url(url) == "https://example.test/Path/Item?id=42"
    assert canonicalise_url("javascript:alert(1)") is None
    assert canonicalise_url(None) is None


def test_item_keeps_original_and_canonical_urls_and_provenance():
    item = _items()[0]
    assert "utm_source" in item["original_url"]
    assert item["canonical_url"] == "https://example.test/news/fomc-statement?id=42"
    assert item["source"]["source_id"] == "src_rss"
    assert item["verification_status"] == "NOT_VERIFIED_BY_COLLECTOR"
    assert item["category_origin"] == "rule_based_heuristic"


def test_summary_is_cleaned_and_capped():
    assert clean_text("<p>Hello &amp; <b>world</b></p>") == "Hello & world"
    long = clean_text("x" * 1000, 350)
    assert len(long) == 350 and long.endswith("…")
    assert clean_text("anything", 0) is None  # snippet disabled for this source


def test_entry_without_title_and_url_is_not_collectable():
    assert build_item({"guid": "g", "title": None, "link": None}, SRC, 350, "t", "t", False, False) is None
    assert build_item({"title": "Only a title"}, SRC, 350, "t", "t", False, False) is not None
