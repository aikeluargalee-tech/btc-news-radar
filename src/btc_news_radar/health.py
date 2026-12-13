"""Source health classification and overall collector status."""
from __future__ import annotations

from dataclasses import dataclass, field

SUCCESS_STATES = {"HEALTHY", "UNCHANGED_304", "DEGRADED"}
FAILURE_STATES = {"FAILED_NETWORK", "FAILED_HTTP", "SOURCE_BLOCKED", "SOURCE_FORMAT_ERROR", "PARSE_FAILED"}

_PARSE_CODE_TO_STATE = {
    "HTML_NOT_FEED": "SOURCE_FORMAT_ERROR",
    "NOT_A_FEED": "SOURCE_FORMAT_ERROR",
    "EMPTY_BODY": "SOURCE_FORMAT_ERROR",
    "BLOCK_PAGE": "SOURCE_BLOCKED",
    "MALFORMED_FEED": "PARSE_FAILED",
    "PARSE_EXCEPTION": "PARSE_FAILED",
}


def state_from_parse_error(code: str | None) -> str:
    return _PARSE_CODE_TO_STATE.get(code or "", "PARSE_FAILED")


@dataclass
class SourceRecord:
    source_id: str
    name: str
    tier: str
    enabled: bool
    feed_url: str
    status: str
    last_attempt_at_utc: str | None = None
    last_success_at_utc: str | None = None
    last_http_status: int | None = None
    items_fetched: int = 0
    new_items: int = 0
    duplicate_items: int = 0
    error_code: str | None = None
    error_message: str | None = None
    feed_title: str | None = None
    status_note: str | None = None

    def to_public(self) -> dict:
        return {
            "source_id": self.source_id,
            "name": self.name,
            "tier": self.tier,
            "enabled": self.enabled,
            "feed_url": self.feed_url,
            "feed_title": self.feed_title,
            "status": self.status,
            "last_attempt_at_utc": self.last_attempt_at_utc,
            "last_success_at_utc": self.last_success_at_utc,
            "last_http_status": self.last_http_status,
            "items_fetched": self.items_fetched,
            "new_items": self.new_items,
            "error_code": self.error_code,
            "error_message": self.error_message,
        }


def summarise(records: list[SourceRecord]) -> dict:
    enabled = [r for r in records if r.enabled]
    healthy = sum(1 for r in enabled if r.status in ("HEALTHY", "UNCHANGED_304"))
    degraded = sum(1 for r in enabled if r.status == "DEGRADED")
    failed = sum(1 for r in enabled if r.status in FAILURE_STATES)
    if not enabled or (healthy + degraded) == 0:
        overall = "FAILED"
    elif degraded or failed:
        overall = "DEGRADED"
    else:
        overall = "HEALTHY"
    return {"overall_status": overall, "enabled_sources_count": len(enabled),
            "healthy_sources_count": healthy, "degraded_sources_count": degraded,
            "failed_sources_count": failed}


def status_message(summary: dict, new_items: int) -> str:
    o = summary["overall_status"]
    if o == "FAILED":
        return "Collection cycle could not retrieve any source. See source health."
    base = (f"Cycle completed: {summary['healthy_sources_count']} of {summary['enabled_sources_count']} "
            f"sources healthy")
    if o == "DEGRADED":
        base += f", {summary['degraded_sources_count']} degraded, {summary['failed_sources_count']} failed"
    base += f"; {new_items} new item(s) collected."
    if new_items == 0:
        base += " Zero new items means nothing new appeared in the monitored feeds, not that nothing happened in the market."
    return base
