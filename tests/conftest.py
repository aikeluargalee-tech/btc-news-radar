"""Shared test helpers: fake HTTP session (no network), temp project roots."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import requests
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).parent / "fixtures"


def fixture_bytes(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


class FakeResponse:
    def __init__(self, status=200, body=b"", headers=None):
        self.status_code = status
        self.headers = headers or {}
        self._body = body
        self.closed = False

    def iter_content(self, chunk_size=65536):
        for i in range(0, len(self._body), chunk_size):
            yield self._body[i:i + chunk_size]

    def close(self):
        self.closed = True


def ok(body: bytes, **headers):
    h = {"Content-Type": "application/rss+xml"}
    h.update(headers)
    return FakeResponse(200, body, h)


class FakeSession:
    """routes: url -> list of FakeResponse | Exception. The last entry repeats."""

    def __init__(self, routes, calls):
        self.routes, self.calls = routes, calls

    def get(self, url, headers=None, timeout=None, stream=False, allow_redirects=True):
        self.calls.append({"url": url, "headers": dict(headers or {})})
        seq = self.routes[url]
        idx = min(sum(1 for c in self.calls if c["url"] == url) - 1, len(seq) - 1)
        item = seq[idx]
        if isinstance(item, Exception):
            raise item
        return item

    def close(self):
        pass


class FakeNet:
    def __init__(self, routes):
        self.routes = routes
        self.calls: list[dict] = []
        self.sleeps: list[float] = []

    def session_factory(self):
        return FakeSession(self.routes, self.calls)

    def sleep(self, seconds):
        self.sleeps.append(seconds)

    def client(self, http_settings):
        from btc_news_radar.http_client import HttpClient
        import random
        return HttpClient(http_settings, session_factory=self.session_factory, sleep=self.sleep,
                          rng=random.Random(1))


TEST_SOURCES = [
    {"id": "src_rss", "name": "Fixture RSS", "tier": "T2", "type": "PUBLISHER_RSS",
     "url": "https://feeds.example.test/rss.xml", "enabled": True, "poll_interval_minutes": 15,
     "category_hints": ["BTC_MARKET"], "summary_max_chars": 350},
    {"id": "src_atom", "name": "Fixture Atom", "tier": "T1", "type": "OFFICIAL_RSS",
     "url": "https://feeds.example.test/atom.xml", "enabled": True, "poll_interval_minutes": 15,
     "category_hints": [], "summary_max_chars": 350},
]


@pytest.fixture
def project(tmp_path):
    """A temp project root with real settings + the given test sources. Returns a factory."""
    def make(sources=None, settings_patch=None):
        root = tmp_path / "proj"
        (root / "config").mkdir(parents=True, exist_ok=True)
        settings = yaml.safe_load((REPO_ROOT / "config" / "settings.yaml").read_text(encoding="utf-8"))
        settings["http"]["stagger_seconds"] = 0
        settings["http"]["max_workers"] = 1
        for section, patch in (settings_patch or {}).items():
            settings[section].update(patch)
        (root / "config" / "settings.yaml").write_text(yaml.safe_dump(settings), encoding="utf-8")
        (root / "config" / "sources.yaml").write_text(
            yaml.safe_dump({"schema_version": "1.0", "sources": sources or TEST_SOURCES}), encoding="utf-8")
        from btc_news_radar.config import load_config
        return load_config(root)
    return make


def default_routes():
    return {
        "https://feeds.example.test/rss.xml": [ok(fixture_bytes("rss_sample.xml"))],
        "https://feeds.example.test/atom.xml": [ok(fixture_bytes("atom_sample.xml"), **{"Content-Type": "application/atom+xml"})],
    }
