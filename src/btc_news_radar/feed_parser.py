"""Parse RSS/Atom bytes into plain entry dicts, and classify non-feed responses."""
from __future__ import annotations

from dataclasses import dataclass, field

import feedparser

_BLOCK_MARKERS = ("captcha", "are you a robot", "verify you are human", "access denied",
                  "request blocked", "cf-challenge", "just a moment...", "unusual traffic")


@dataclass
class ParsedFeed:
    ok: bool
    error_code: str | None = None
    error_message: str | None = None
    feed_title: str | None = None
    entries: list[dict] = field(default_factory=list)
    degraded: bool = False  # parsed, but the XML was not perfectly well-formed


def _looks_like_html(body: bytes, content_type: str | None) -> bool:
    head = body[:1024].lstrip().lower()
    if head.startswith((b"<!doctype html", b"<html")):
        return True
    return bool(content_type and "text/html" in content_type.lower() and b"<rss" not in head and b"<feed" not in head)


def _entry_to_dict(e) -> dict:
    src = e.get("source") or {}
    tags = [t.get("term") for t in (e.get("tags") or []) if t.get("term")]
    return {
        "guid": e.get("id") or None,
        "title": e.get("title") or None,
        "link": e.get("link") or None,
        "summary": e.get("summary") or None,
        "author": e.get("author") or None,
        "publisher": src.get("title") if hasattr(src, "get") else None,
        "published_raw": e.get("published") or e.get("updated") or None,
        "published_parsed": e.get("published_parsed") or e.get("updated_parsed"),
        "categories": tags,
    }


def parse_feed(body: bytes, content_type: str | None = None) -> ParsedFeed:
    if not body.strip():
        return ParsedFeed(False, "EMPTY_BODY", "Empty response body")
    if _looks_like_html(body, content_type):
        text = body[:20000].decode("utf-8", "ignore").lower()
        if any(m in text for m in _BLOCK_MARKERS):
            return ParsedFeed(False, "BLOCK_PAGE", "Source returned a block/challenge page; not bypassed")
        return ParsedFeed(False, "HTML_NOT_FEED", "Source returned an HTML page instead of an RSS/Atom feed")
    try:
        parsed = feedparser.parse(body)
    except Exception as exc:  # feedparser is lenient, but never let a parser bug kill the run
        return ParsedFeed(False, "PARSE_EXCEPTION", f"Parser error: {type(exc).__name__}")
    title = (parsed.feed.get("title") if parsed.feed else None) or None
    entries = [_entry_to_dict(e) for e in parsed.entries]
    version = parsed.get("version") or ""
    if not version and not entries:
        return ParsedFeed(False, "NOT_A_FEED", "Response is not recognisable RSS/Atom")
    if parsed.bozo and not entries and not title:
        return ParsedFeed(False, "MALFORMED_FEED", "Malformed feed and no usable entries")
    exc_name = type(parsed.get("bozo_exception")).__name__ if parsed.bozo else ""
    harmless = {"CharacterEncodingOverride", "NonXMLContentType"}  # cosmetic header mismatches
    return ParsedFeed(True, feed_title=title, entries=entries, degraded=bool(parsed.bozo) and exc_name not in harmless)
