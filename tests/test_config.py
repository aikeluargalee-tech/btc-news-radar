import pytest
import yaml

from btc_news_radar.config import (ConfigError, build_google_news_url, load_config, validate_settings,
                                   validate_sources)
from conftest import REPO_ROOT, TEST_SOURCES


def test_real_configuration_is_valid():
    cfg = load_config(REPO_ROOT)
    assert len(cfg.sources) >= 13
    ids = [s.id for s in cfg.sources]
    assert len(ids) == len(set(ids))
    # Every required Google News query is present as a separate T3 source.
    for sid in ("gn_btc_breaking", "gn_btc_etf_institutional", "gn_crypto_exchange_risk", "gn_crypto_regulation",
                "gn_macro_fed", "gn_stablecoin_liquidity", "gn_geopolitical_financial"):
        assert next(s for s in cfg.sources if s.id == sid).tier == "T3"
    cftc = next(s for s in cfg.sources if s.id == "cftc_press_releases")
    assert cftc.enabled is True and cftc.tier == "T1"
    gh_adv = next(s for s in cfg.sources if s.id == "bitcoin_github_advisories")
    assert gh_adv.enabled is False and gh_adv.status_note == "DISABLED_PENDING_REVALIDATION"


def test_google_news_url_is_correctly_encoded():
    url = build_google_news_url('"Bitcoin ETF" OR BTC & more')
    assert url.startswith("https://news.google.com/rss/search?q=")
    assert "%22Bitcoin%20ETF%22%20OR%20BTC%20%26%20more" in url
    assert url.endswith("&hl=en-US&gl=US&ceid=US:en")
    assert " " not in url and '"' not in url


def _src(**over):
    d = dict(TEST_SOURCES[0])
    d.update(over)
    return {"schema_version": "1.0", "sources": [d]}


@pytest.mark.parametrize("patch", [
    {"id": "Bad ID"}, {"tier": "T4"}, {"tier": "T9"}, {"type": "X_SCRAPER"}, {"url": "http://insecure.test/x"},
    {"enabled": "yes"}, {"poll_interval_minutes": 15}, {"category_hints": ["BULLISH"]}, {"summary_max_chars": -1},
])
def test_invalid_source_rejected(patch):
    with pytest.raises(ConfigError):
        validate_sources(_src(**patch))


def test_duplicate_source_ids_rejected():
    raw = {"schema_version": "1.0", "sources": [TEST_SOURCES[0], TEST_SOURCES[0]]}
    with pytest.raises(ConfigError, match="duplicate"):
        validate_sources(raw)


def test_google_news_requires_query_and_t3():
    base = {"id": "gn_x", "name": "GN", "tier": "T3", "type": "GOOGLE_NEWS_RSS", "enabled": True,
            "category_hints": [], "summary_max_chars": 0}
    with pytest.raises(ConfigError):
        validate_sources({"schema_version": "1.0", "sources": [base]})
    ok_src = validate_sources({"schema_version": "1.0", "sources": [dict(base, query="bitcoin etf")]})
    assert "q=bitcoin%20etf" in ok_src[0].url
    with pytest.raises(ConfigError):
        validate_sources({"schema_version": "1.0", "sources": [dict(base, query="x", tier="T2")]})


def test_settings_validation_rejects_bad_retention():
    raw = yaml.safe_load((REPO_ROOT / "config" / "settings.yaml").read_text(encoding="utf-8"))
    validate_settings(raw)
    raw["retention"]["seen_id_days"] = 10  # shorter than archive_days: would re-collect pruned items
    with pytest.raises(ConfigError):
        validate_settings(raw)


def test_missing_config_is_fatal(tmp_path):
    with pytest.raises(ConfigError):
        load_config(tmp_path)
