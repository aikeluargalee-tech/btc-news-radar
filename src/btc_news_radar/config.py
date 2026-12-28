"""Configuration loading and validation (config/settings.yaml, config/sources.yaml)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote

import yaml

CATEGORIES = [
    "BTC_MARKET",
    "ETF_INSTITUTIONAL",
    "MACRO_POLICY",
    "MACRO_DATA_RELEASE",
    "REGULATION_LEGAL",
    "EXCHANGE_COUNTERPARTY",
    "STABLECOIN_LIQUIDITY",
    "CUSTODY_CYBERSECURITY",
    "PROTOCOL_QUANTUM_SECURITY",
    "WHALE_TREASURY_FLOWS",
    "GEOPOLITICAL_SYSTEMIC",
    "CRYPTO_INDUSTRY",
    "GENERAL_UNCLASSIFIED",
]
TIERS = {"T1", "T2", "T3"}  # T4 (social/manual) is never collected automatically in V1
SOURCE_TYPES = {"OFFICIAL_RSS", "PUBLISHER_RSS", "GOOGLE_NEWS_RSS"}
GOOGLE_NEWS_BASE = "https://news.google.com/rss/search"
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_]{1,63}$")


class ConfigError(Exception):
    """Raised for any invalid configuration. Fatal: the run must fail."""


def build_google_news_url(query: str) -> str:
    """Build a correctly URL-encoded Google News RSS search URL."""
    return f"{GOOGLE_NEWS_BASE}?q={quote(query, safe='')}&hl=en-US&gl=US&ceid=US:en"


@dataclass(frozen=True)
class Source:
    id: str
    name: str
    tier: str
    type: str
    url: str
    enabled: bool
    category_hints: tuple[str, ...]
    summary_max_chars: int
    query: str | None = None
    status_note: str | None = None
    needs_contact_user_agent: bool = False


@dataclass
class Settings:
    raw: dict[str, Any]

    def get(self, *path: str, default: Any = None) -> Any:
        node: Any = self.raw
        for key in path:
            if not isinstance(node, dict) or key not in node:
                return default
            node = node[key]
        return node

    @property
    def categories(self) -> dict[str, list[str]]:
        return self.raw["categories"]


@dataclass
class Config:
    root: Path
    settings: Settings
    sources: list[Source] = field(default_factory=list)

    @property
    def enabled_sources(self) -> list[Source]:
        return [s for s in self.sources if s.enabled]

    @property
    def archive_path(self) -> Path:
        return self.root / "data" / "archive" / "news_archive.json"

    @property
    def state_path(self) -> Path:
        return self.root / "data" / "state" / "collector_state.json"

    @property
    def validators_path(self) -> Path:
        return self.root / "data" / "state" / "source_validators.json"

    @property
    def site_data_dir(self) -> Path:
        return self.root / "site" / "data"


def _require(cond: bool, msg: str) -> None:
    if not cond:
        raise ConfigError(msg)


def _load_yaml(path: Path) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
    except FileNotFoundError as exc:
        raise ConfigError(f"Missing configuration file: {path}") from exc
    except yaml.YAMLError as exc:
        raise ConfigError(f"Invalid YAML in {path}: {exc}") from exc
    _require(isinstance(data, dict), f"{path} must contain a YAML mapping at the top level")
    return data


def validate_settings(raw: dict) -> None:
    _require(raw.get("schema_version") == "1.0", "settings.yaml: unsupported schema_version")
    for section in ("http", "collection", "retention", "freshness", "clustering", "categories"):
        _require(isinstance(raw.get(section), dict), f"settings.yaml: missing section '{section}'")
    http = raw["http"]
    for key in ("user_agent", "connect_timeout_seconds", "read_timeout_seconds",
                "max_response_bytes", "max_attempts", "max_workers"):
        _require(key in http, f"settings.yaml: http.{key} is required")
    _require(1 <= int(http["max_attempts"]) <= 5, "settings.yaml: http.max_attempts must be 1-5")
    _require(1 <= int(http["max_workers"]) <= 6, "settings.yaml: http.max_workers must be 1-6")
    _require(5 <= float(http["read_timeout_seconds"]) <= 60, "settings.yaml: read timeout must be 5-60s")
    ret = raw["retention"]
    for key in ("archive_days", "archive_max_items", "seen_id_days", "seen_id_max", "latest_items"):
        _require(isinstance(ret.get(key), int) and ret[key] > 0, f"settings.yaml: retention.{key} must be a positive integer")
    _require(ret["seen_id_days"] >= ret["archive_days"],
             "settings.yaml: retention.seen_id_days must be >= archive_days (prevents re-collecting pruned items)")
    if "t3_max_items_per_source" in ret:
        _require(isinstance(ret["t3_max_items_per_source"], int) and ret["t3_max_items_per_source"] > 0,
                 "settings.yaml: retention.t3_max_items_per_source must be a positive integer")
    base = raw["collection"].get("baseline_items_per_source")
    _require(isinstance(base, int) and 0 < base <= 100, "settings.yaml: collection.baseline_items_per_source must be 1-100")
    cats = raw["categories"]
    for name, phrases in cats.items():
        _require(name in CATEGORIES and name != "GENERAL_UNCLASSIFIED",
                 f"settings.yaml: unknown category '{name}'")
        _require(isinstance(phrases, list) and all(isinstance(p, str) and p.strip() for p in phrases),
                 f"settings.yaml: categories.{name} must be a list of non-empty strings")
    cf = raw.get("commentary_filter")
    if cf is not None:
        _require(isinstance(cf, dict), "settings.yaml: commentary_filter must be a mapping")
        for key in ("drop_terms", "decision_maker_overrides"):
            vals = cf.get(key, [])
            _require(isinstance(vals, list) and all(isinstance(p, str) and p.strip() for p in vals),
                     f"settings.yaml: commentary_filter.{key} must be a list of non-empty strings")


def validate_sources(raw: dict) -> list[Source]:
    _require(raw.get("schema_version") == "1.0", "sources.yaml: unsupported schema_version")
    entries = raw.get("sources")
    _require(isinstance(entries, list) and entries, "sources.yaml: 'sources' must be a non-empty list")
    seen: set[str] = set()
    out: list[Source] = []
    for i, e in enumerate(entries):
        where = f"sources.yaml entry #{i + 1}"
        _require(isinstance(e, dict), f"{where}: must be a mapping")
        sid = e.get("id")
        _require(isinstance(sid, str) and _ID_RE.match(sid), f"{where}: invalid or missing id (lowercase letters, digits, _)")
        where = f"source '{sid}'"
        _require(sid not in seen, f"{where}: duplicate id")
        seen.add(sid)
        _require(isinstance(e.get("name"), str) and e["name"].strip(), f"{where}: name is required")
        _require(e.get("tier") in TIERS, f"{where}: tier must be one of {sorted(TIERS)} (T4 is not auto-collected)")
        _require(e.get("type") in SOURCE_TYPES, f"{where}: type must be one of {sorted(SOURCE_TYPES)}")
        _require(isinstance(e.get("enabled"), bool), f"{where}: enabled must be true or false")
        _require("poll_interval_minutes" not in e,
                 f"{where}: 'poll_interval_minutes' is no longer supported (every enabled source is fetched on each "
                 "scheduled run); remove it")
        hints = e.get("category_hints", [])
        _require(isinstance(hints, list) and all(h in CATEGORIES for h in hints), f"{where}: unknown category hint")
        smc = e.get("summary_max_chars")
        _require(isinstance(smc, int) and 0 <= smc <= 1000, f"{where}: summary_max_chars must be an integer 0-1000")
        query = None
        if e["type"] == "GOOGLE_NEWS_RSS":
            query = e.get("query")
            _require(isinstance(query, str) and query.strip(), f"{where}: GOOGLE_NEWS_RSS requires a 'query'")
            _require(e["tier"] == "T3", f"{where}: Google News sources must be tier T3")
            url = build_google_news_url(query)
        else:
            url = e.get("url")
            _require(isinstance(url, str) and url.startswith("https://"), f"{where}: url must be an https:// URL")
        note = e.get("status_note")
        if not e["enabled"] and note is not None:
            _require(note == "DISABLED_PENDING_REVALIDATION", f"{where}: unknown status_note")
        out.append(Source(
            id=sid, name=e["name"].strip(), tier=e["tier"], type=e["type"], url=url,
            enabled=e["enabled"],
            category_hints=tuple(hints), summary_max_chars=smc, query=query,
            status_note=note, needs_contact_user_agent=bool(e.get("needs_contact_user_agent", False)),
        ))
    return out


def load_config(root: str | Path = ".") -> Config:
    root = Path(root).resolve()
    settings_raw = _load_yaml(root / "config" / "settings.yaml")
    validate_settings(settings_raw)
    sources = validate_sources(_load_yaml(root / "config" / "sources.yaml"))
    return Config(root=root, settings=Settings(settings_raw), sources=sources)
