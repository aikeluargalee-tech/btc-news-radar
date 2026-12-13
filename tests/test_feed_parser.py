from btc_news_radar.feed_parser import parse_feed
from conftest import fixture_bytes


def test_rss_parsing():
    p = parse_feed(fixture_bytes("rss_sample.xml"), "application/rss+xml")
    assert p.ok and p.feed_title == "Fixture RSS Feed"
    assert len(p.entries) == 4
    first = p.entries[0]
    assert first["guid"] == "guid-fomc-1"
    assert "FOMC" in first["title"]
    assert first["categories"] == ["Monetary Policy"]
    assert first["published_raw"] == "Wed, 10 Dec 2026 19:00:00 -0500"


def test_atom_parsing():
    p = parse_feed(fixture_bytes("atom_sample.xml"), "application/atom+xml")
    assert p.ok and p.feed_title == "Fixture Atom Feed"
    assert len(p.entries) == 2
    e = p.entries[0]
    assert e["link"] == "https://example.test/atom/stablecoin-reserves"
    assert e["author"] == "Reporter One"
    assert e["guid"] == "urn:uuid:atom-entry-1"


def test_google_news_publisher_extracted():
    p = parse_feed(fixture_bytes("google_news_sample.xml"))
    assert p.entries[0]["publisher"] == "Example Wire"


def test_html_block_page_is_a_failure_not_an_empty_feed():
    p = parse_feed(fixture_bytes("blocked_page.html"), "text/html")
    assert not p.ok and p.error_code == "BLOCK_PAGE"


def test_plain_html_is_format_error():
    p = parse_feed(b"<html><body>Not found</body></html>", "text/html")
    assert not p.ok and p.error_code == "HTML_NOT_FEED"


def test_empty_and_garbage_are_failures():
    assert parse_feed(b"   ").error_code == "EMPTY_BODY"
    assert not parse_feed(b"this is not xml at all").ok
    assert not parse_feed(b"<rss><channel><title>broken").entries


def test_valid_feed_with_zero_entries_is_ok():
    p = parse_feed(b'<?xml version="1.0"?><rss version="2.0"><channel><title>Empty</title></channel></rss>')
    assert p.ok and p.entries == []
