import requests

from btc_news_radar.http_client import build_user_agent, parse_retry_after
from conftest import FakeNet, FakeResponse, ok

URL = "https://feeds.example.test/rss.xml"
HTTP = {"user_agent": "TestUA/1.0", "connect_timeout_seconds": 5, "read_timeout_seconds": 10,
        "max_response_bytes": 1000, "max_attempts": 3, "backoff_base_seconds": 1.0,
        "backoff_max_seconds": 20.0, "max_retry_after_seconds": 60}


def test_http_304_is_successful_unchanged_and_sends_validators():
    net = FakeNet({URL: [FakeResponse(304)]})
    res = net.client(HTTP).fetch(URL, {"etag": '"abc"', "last_modified": "Thu, 01 Jan 2026 00:00:00 GMT"})
    assert res.outcome == "NOT_MODIFIED" and res.http_status == 304
    sent = net.calls[0]["headers"]
    assert sent["If-None-Match"] == '"abc"' and sent["If-Modified-Since"].startswith("Thu, 01 Jan 2026")
    assert sent["User-Agent"] == "TestUA/1.0"


def test_http_429_respects_retry_after_then_succeeds():
    net = FakeNet({URL: [FakeResponse(429, headers={"Retry-After": "7"}), ok(b"<rss/>")]})
    res = net.client(HTTP).fetch(URL)
    assert res.outcome == "OK" and res.attempts == 2
    assert net.sleeps == [7.0]  # waited exactly what the server asked


def test_http_429_with_excessive_retry_after_is_not_waited_for():
    net = FakeNet({URL: [FakeResponse(429, headers={"Retry-After": "3600"})]})
    res = net.client(HTTP).fetch(URL)
    assert res.outcome == "FAILED_HTTP" and res.http_status == 429
    assert net.sleeps == [] and len(net.calls) == 1


def test_transient_errors_use_bounded_retry_with_backoff():
    net = FakeNet({URL: [FakeResponse(503)]})  # always fails
    res = net.client(HTTP).fetch(URL)
    assert res.outcome == "FAILED_HTTP" and res.http_status == 503
    assert len(net.calls) == 3                       # bounded by max_attempts
    assert len(net.sleeps) == 2                      # no sleep after the final attempt
    assert 1.0 <= net.sleeps[0] < 1.6 and 2.0 <= net.sleeps[1] < 2.6   # exponential + jitter


def test_network_exception_retries_then_recovers():
    net = FakeNet({URL: [requests.exceptions.ConnectTimeout("timeout"), ok(b"<rss/>")]})
    res = net.client(HTTP).fetch(URL)
    assert res.outcome == "OK" and res.attempts == 2


def test_network_failure_after_retries_is_reported():
    net = FakeNet({URL: [requests.exceptions.ConnectionError("down")]})
    res = net.client(HTTP).fetch(URL)
    assert res.outcome == "FAILED_NETWORK" and res.error_code == "ConnectionError" and len(net.calls) == 3


def test_permanent_4xx_is_not_retried():
    net = FakeNet({URL: [FakeResponse(404)]})
    res = net.client(HTTP).fetch(URL)
    assert res.outcome == "FAILED_HTTP" and len(net.calls) == 1 and net.sleeps == []


def test_403_is_recorded_as_blocked_and_never_bypassed():
    net = FakeNet({URL: [FakeResponse(403)]})
    res = net.client(HTTP).fetch(URL)
    assert res.outcome == "SOURCE_BLOCKED" and len(net.calls) == 1


def test_oversized_response_rejected():
    net = FakeNet({URL: [ok(b"x" * 5000)]})
    res = net.client(HTTP).fetch(URL)
    assert res.outcome == "FAILED_HTTP" and res.error_code == "RESPONSE_TOO_LARGE"


def test_validators_returned_from_200():
    net = FakeNet({URL: [ok(b"<rss/>", ETag='"v1"', **{"Last-Modified": "Mon, 01 Dec 2026 00:00:00 GMT"})]})
    res = net.client(HTTP).fetch(URL)
    assert res.etag == '"v1"' and res.last_modified.startswith("Mon, 01 Dec")


def test_parse_retry_after_formats():
    assert parse_retry_after("12") == 12.0
    assert parse_retry_after("garbage") is None
    assert parse_retry_after(None) is None
    assert parse_retry_after("Wed, 21 Oct 2026 07:28:30 GMT", now_fn=lambda: 1792567700.0) is not None


def test_contact_is_only_added_when_operator_configures_it(monkeypatch):
    monkeypatch.delenv("BTC_NEWS_RADAR_CONTACT", raising=False)
    assert build_user_agent("UA/1") == "UA/1"
    monkeypatch.setenv("BTC_NEWS_RADAR_CONTACT", "ops@example.test")
    assert build_user_agent("UA/1") == "UA/1 contact: ops@example.test"
