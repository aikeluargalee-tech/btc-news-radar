"""Normalisation: URLs, timestamps, text snippets, stable IDs and item records."""
from __future__ import annotations

import calendar
import hashlib
import html
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from btc_news_radar import SCHEMA_VERSION

TRACKING_PARAMS = {"fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid", "igshid", "yclid",
                   "_hsenc", "_hsmi", "ref_src", "ocid"}
TRACKING_PREFIXES = ("utm_",)
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def iso_z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso_z(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def canonicalise_url(url: str | None) -> str | None:
    """Lowercase host, drop fragment, drop known tracking params. Keeps path and meaningful params."""
    if not url:
        return None
    url = url.strip()
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if k.lower() not in TRACKING_PARAMS and not k.lower().startswith(TRACKING_PREFIXES)]
    netloc = parts.netloc.lower()
    return urlunsplit((parts.scheme, netloc, parts.path, urlencode(query), ""))


def parse_pub_date(raw: str | None, parsed_struct) -> str | None:
    """UTC ISO string, or None if absent/unsafe. Never substitutes the collection time.

    Prefer the raw string when it carries an explicit timezone (RFC 822 / ISO 8601).
    Fall back to feedparser's struct_time (which it normalises to UTC). If neither works: None.
    """
    if raw:
        try:
            dt = parsedate_to_datetime(raw.strip())
            if dt.tzinfo is not None:
                return iso_z(dt)
        except (TypeError, ValueError, IndexError):
            pass
        try:
            txt = raw.strip().replace("Z", "+00:00")
            dt = datetime.fromisoformat(txt)
            if dt.tzinfo is not None:
                return iso_z(dt)
        except ValueError:
            pass
    if parsed_struct:
        try:
            return iso_z(datetime.fromtimestamp(calendar.timegm(parsed_struct), tz=timezone.utc))
        except (TypeError, ValueError, OverflowError):
            return None
    return None


def clean_text(text: str | None, max_chars: int | None = None) -> str | None:
    if not text:
        return None
    text = _TAG_RE.sub(" ", text)
    text = html.unescape(text)
    text = _WS_RE.sub(" ", text).strip()
    if not text:
        return None
    if max_chars is not None:
        if max_chars <= 0:
            return None
        if len(text) > max_chars:
            text = text[: max_chars - 1].rstrip() + "…"
    return text


def normalise_title(title: str | None) -> str:
    return _WS_RE.sub(" ", (title or "").lower()).strip()


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def dedup_keys(source_id: str, guid: str | None, canonical_url: str | None, title: str | None) -> list[str]:
    """Ordered dedup keys: GUID (per source), exact canonical URL, else source+normalised title."""
    keys = []
    if guid:
        keys.append(f"guid|{source_id}|{guid.strip()}")
    if canonical_url:
        keys.append(f"url|{canonical_url}")
    if not keys:
        nt = normalise_title(title)
        if nt:
            keys.append(f"title|{source_id}|{nt}")
    return keys


def key_hash(key: str) -> str:
    """Compact, stable hash used in the seen-state (96 bits of SHA-256)."""
    return _sha(key)[:24]


def make_item_id(primary_key: str) -> str:
    return "sha256:" + _sha(primary_key)


def build_item(entry: dict, source, source_summary_max: int, fetched_at: str, first_seen: str,
               is_backfill: bool, baseline: bool) -> dict | None:
    """Convert one parsed feed entry into a normalised item record. None if not collectable."""
    title = clean_text(entry.get("title"))
    original_url = (entry.get("link") or "").strip() or None
    canonical = canonicalise_url(original_url)
    if not title and not original_url:
        return None
    keys = dedup_keys(source.id, entry.get("guid"), canonical, title)
    if not keys:
        return None
    published_raw = entry.get("published_raw")
    publisher = clean_text(entry.get("publisher")) or (source.name if source.type != "GOOGLE_NEWS_RSS" else None)
    return {
        "schema_version": SCHEMA_VERSION,
        "item_id": make_item_id(keys[0]),
        "source": {
            "source_id": source.id,
            "name": source.name,
            "tier": source.tier,
            "type": source.type,
            "feed_url": source.url,
        },
        "source_item_id": entry.get("guid"),
        "title": title,
        "summary": clean_text(entry.get("summary"), source_summary_max),
        "publisher": publisher,
        "author": clean_text(entry.get("author")),
        "original_url": original_url,
        "canonical_url": canonical,
        "published_at_raw": published_raw,
        "published_at_utc": parse_pub_date(published_raw, entry.get("published_parsed")),
        "first_seen_at_utc": first_seen,
        "fetched_at_utc": fetched_at,
        "feed_categories": [c for c in (clean_text(c) for c in entry.get("categories", [])) if c],
        "category_candidates": [],
        "matched_keywords": [],
        "category_origin": "rule_based_heuristic",
        "related_cluster_id": None,
        "is_backfill": is_backfill,
        "first_run_baseline": baseline,
        "verification_status": "NOT_VERIFIED_BY_COLLECTOR",
        "ai_review_status": "NOT_REVIEWED",
        "parse_status": "PARSED",
        "_keys": keys,  # internal; removed before persisting (see state_store)
    }
