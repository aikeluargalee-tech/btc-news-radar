"""Public JSON outputs (site/data/*.json) and the ephemeral run report."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from btc_news_radar import SCHEMA_VERSION, __version__, state_store
from btc_news_radar.config import Config
from btc_news_radar.health import SourceRecord, status_message, summarise
from btc_news_radar.normalise import iso_z, parse_iso_z

SORTED_BY = "min(published_at_utc, first_seen_at_utc), else first_seen_at_utc (newest first)"
PUBLIC_FILES = ("latest_news.json", "news_archive.json", "collector_status.json", "source_health.json")


def _runtime_path(config: Config) -> Path:
    return config.root / ".runtime" / "run_report.json"


def write_run_report(config: Config, report: dict, records: list[SourceRecord]) -> None:
    state_store.atomic_write_json(_runtime_path(config), {
        "schema_version": SCHEMA_VERSION, "report": report, "sources": [r.to_public() for r in records]})


def read_run_report(config: Config) -> tuple[dict, list[dict]] | None:
    try:
        data = json.loads(_runtime_path(config).read_text(encoding="utf-8"))
        return data["report"], data["sources"]
    except (OSError, ValueError, KeyError):
        return None


def _public_item(item: dict) -> dict:
    return {k: v for k, v in item.items() if not k.startswith("_")}


def _sort_time(item: dict) -> str:
    pub = item.get("published_at_utc")
    seen = item["first_seen_at_utc"]
    if not pub or pub > seen:
        return seen
    return pub


def _workflow_run_url() -> str | None:
    server = os.environ.get("GITHUB_SERVER_URL")
    repo = os.environ.get("GITHUB_REPOSITORY")
    run_id = os.environ.get("GITHUB_RUN_ID")
    if server and repo and run_id and server.startswith("https://"):
        return f"{server}/{repo}/actions/runs/{run_id}"
    return None


def build_site_data(config: Config, report: dict, source_dicts, archive_items: list[dict],
                    generated_at: datetime | None = None) -> dict:
    """Write the four public JSON files into site/data/. Returns the documents (for tests)."""
    gen = generated_at or datetime.now(timezone.utc)
    gen_s = iso_z(gen)
    rs = config.settings.raw["retention"]
    sources = [r.to_public() if isinstance(r, SourceRecord) else r for r in source_dicts]

    items = sorted((_public_item(i) for i in archive_items),
                   key=lambda i: (_sort_time(i), i["first_seen_at_utc"], i["item_id"]), reverse=True)
    latest = items[: int(rs["latest_items"])]

    last_ok = report.get("last_successful_cycle_at_utc")
    stale_minutes = float(config.settings.raw["freshness"]["stale_minutes"])
    last_ok_dt = parse_iso_z(last_ok)
    stale = last_ok_dt is None or (gen - last_ok_dt).total_seconds() / 60 > stale_minutes
    overall = report["overall_status"]
    summary = {k: report[k] for k in ("overall_status", "enabled_sources_count", "healthy_sources_count",
                                      "degraded_sources_count", "failed_sources_count")}

    status_doc = {
        "schema_version": SCHEMA_VERSION,
        "generated_at_utc": gen_s,
        "collector_version": __version__,
        "workflow_run_url": _workflow_run_url(),
        "overall_status": overall,
        "last_attempt_at_utc": report["run_at_utc"],
        "last_successful_cycle_at_utc": last_ok,
        "new_items_count": report["new_items_count"],
        "fetched_items_count": report["fetched_items_count"],
        "duplicate_items_count": report["duplicate_items_count"],
        "first_run_baseline_items_count": report.get("first_run_baseline_items_count", 0),
        "enabled_sources_count": report["enabled_sources_count"],
        "healthy_sources_count": report["healthy_sources_count"],
        "degraded_sources_count": report["degraded_sources_count"],
        "failed_sources_count": report["failed_sources_count"],
        "freshness_thresholds_minutes": {"fresh": config.settings.raw["freshness"]["fresh_minutes"],
                                         "stale": config.settings.raw["freshness"]["stale_minutes"]},
        "stale_warning": stale,
        "message": status_message(summary, report["new_items_count"]),
        "notice": "Scheduled refresh is best-effort and is not a real-time feed.",
    }
    docs = {
        "latest_news.json": {
            "schema_version": SCHEMA_VERSION, "generated_at_utc": gen_s,
            "collector_status": overall, "last_successful_cycle_at_utc": last_ok,
            "sorted_by": SORTED_BY, "item_count": len(latest), "items": latest},
        "news_archive.json": {
            "schema_version": SCHEMA_VERSION, "generated_at_utc": gen_s,
            "retention_days": rs["archive_days"], "item_count": len(items),
            "sorted_by": SORTED_BY, "items": items},
        "collector_status.json": status_doc,
        "source_health.json": {
            "schema_version": SCHEMA_VERSION, "generated_at_utc": gen_s, "sources": sources},
    }
    for name, doc in docs.items():
        state_store.atomic_write_json(config.site_data_dir / name, doc)
    return docs


def build_from_disk(config: Config) -> dict:
    """Rebuild site/data from the committed archive plus the latest run report (if any)."""
    archive = state_store.load_archive(config.archive_path)
    loaded = read_run_report(config)
    if loaded is None:
        # No collection has run in this environment: say so honestly rather than inventing health.
        records = [SourceRecord(source_id=s.id, name=s.name, tier=s.tier, enabled=s.enabled, feed_url=s.url,
                                status=("DISABLED" if not s.enabled and not s.status_note else
                                        (s.status_note or "NOT_CHECKED")))
                   for s in config.sources]
        summary = summarise([r for r in records])
        report = {"run_at_utc": None, "last_successful_cycle_at_utc": None, "new_items_count": 0,
                  "fetched_items_count": 0, "duplicate_items_count": 0, **summary}
        report["overall_status"] = "FAILED"
        return build_site_data(config, report, records, archive)
    report, sources = loaded
    return build_site_data(config, report, sources, archive)
