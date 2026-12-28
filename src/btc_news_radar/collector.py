"""One collection cycle: fetch -> parse -> normalise -> dedupe -> persist -> export."""
from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from btc_news_radar import state_store
from btc_news_radar.categorise import Categoriser
from btc_news_radar.config import Config, Source
from btc_news_radar.deduplicate import assign_clusters, is_duplicate, prune_seen, register_keys
from btc_news_radar.feed_parser import ParsedFeed, parse_feed
from btc_news_radar.health import SUCCESS_STATES, SourceRecord, state_from_parse_error, summarise
from btc_news_radar.http_client import FetchResult, HttpClient, build_user_agent
from btc_news_radar.normalise import build_item, iso_z, parse_iso_z

EXIT_OK = 0
EXIT_ALL_SOURCES_FAILED = 2  # outputs are valid and truthful, but nothing could be collected
EXIT_FATAL = 3


@dataclass
class RunResult:
    exit_code: int
    report: dict
    records: list[SourceRecord] = field(default_factory=list)


def sort_time(item: dict) -> str:
    """Timestamp used to order items: publication time clamped to first-seen time.

    Future-dated items (e.g. scheduled maintenance windows) stay in their own slot
    instead of pinning permanently above real breaking news. Stored fields are unchanged.
    """
    pub = item.get("published_at_utc")
    seen = item["first_seen_at_utc"]
    if not pub or pub > seen:
        return seen
    return pub


def sort_items(items: list[dict]) -> list[dict]:
    return sorted(items, key=lambda i: (sort_time(i), i["first_seen_at_utc"], i["item_id"]), reverse=True)


def _fetch_one(client: HttpClient, source: Source, validators: dict, delay: float, sleep, base_ua: str):
    if delay:
        sleep(delay)
    ua = build_user_agent(base_ua, source.needs_contact_user_agent)
    res = client.fetch(source.url, validators.get(source.id), user_agent=ua)
    parsed = None
    if res.outcome == "OK":
        parsed = parse_feed(res.body, res.content_type)
    return res, parsed


def _load_previous_health(site_dir: Path) -> dict[str, dict]:
    try:
        data = json.loads((site_dir / "source_health.json").read_text(encoding="utf-8"))
        return {s["source_id"]: s for s in data.get("sources", [])}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def load_previous_status(site_dir: Path) -> dict:
    try:
        return json.loads((site_dir / "collector_status.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def run_once(config: Config, now: datetime | None = None, client: HttpClient | None = None,
             sleep=time.sleep) -> RunResult:
    from btc_news_radar import export  # local import avoids a cycle

    now = now or datetime.now(timezone.utc)
    now_s = iso_z(now)
    s = config.settings
    http_s = s.raw["http"]
    client = client or HttpClient(http_s, sleep=sleep)

    # 1-2. Load persistent state (fatal if unreadable: never overwrite what we cannot read).
    archive = state_store.load_archive(config.archive_path)
    state = state_store.load_state(config.state_path)
    seen: dict[str, str] = dict(state["seen"])
    baselined: set[str] = set(state["baselined_sources"])
    validators = state_store.load_validators(config.validators_path)
    prev_health = _load_previous_health(config.site_data_dir)
    prev_status = load_previous_status(config.site_data_dir)

    # 3. Fetch enabled sources independently (bounded concurrency, staggered starts).
    enabled = config.enabled_sources
    stagger = float(http_s.get("stagger_seconds", 0))
    base_ua = http_s["user_agent"]
    results: dict[str, tuple[FetchResult, ParsedFeed | None]] = {}
    with ThreadPoolExecutor(max_workers=int(http_s["max_workers"])) as pool:
        futures = {}
        for idx, src in enumerate(enabled):
            futures[src.id] = pool.submit(_fetch_one, client, src, validators, stagger if idx > 0 else 0,
                                          sleep, base_ua)
        for src in enabled:
            try:
                results[src.id] = futures[src.id].result()
            except Exception as exc:  # one source must never stop the others
                results[src.id] = (FetchResult("FAILED_NETWORK", error_code="UNEXPECTED_ERROR",
                                               error_message=f"Unexpected {type(exc).__name__}"), None)

    categoriser = Categoriser(s.categories, s.get("commentary_filter"))
    retention_cutoff = now - timedelta(days=int(s.get("retention", "archive_days")))
    baseline_n = int(s.get("collection", "baseline_items_per_source"))
    max_entries = int(s.get("collection", "max_items_per_fetch"))
    default_summary = int(s.get("collection", "default_summary_max_chars"))

    records: list[SourceRecord] = []
    new_items: list[dict] = []
    totals = {"fetched": 0, "duplicates": 0, "baseline": 0, "baseline_unarchived": 0, "too_old": 0}
    new_validators = dict(validators)

    for src in config.sources:
        prev = prev_health.get(src.id, {})
        rec = SourceRecord(source_id=src.id, name=src.name, tier=src.tier, enabled=src.enabled,
                           feed_url=src.url, status="DISABLED", status_note=src.status_note,
                           last_success_at_utc=prev.get("last_success_at_utc"))
        records.append(rec)
        if not src.enabled:
            rec.status = src.status_note or "DISABLED"
            rec.last_attempt_at_utc = prev.get("last_attempt_at_utc")
            continue
        res, parsed = results[src.id]
        rec.last_attempt_at_utc = now_s
        rec.last_http_status = res.http_status
        if res.outcome == "NOT_MODIFIED":
            rec.status = "UNCHANGED_304"
            rec.last_success_at_utc = now_s
            rec.feed_title = prev.get("feed_title")
            continue
        if res.outcome != "OK":
            rec.status = res.outcome
            rec.error_code, rec.error_message = res.error_code, res.error_message
            continue
        if parsed is None or not parsed.ok:
            rec.status = state_from_parse_error(parsed.error_code if parsed else None)
            rec.error_code = parsed.error_code if parsed else "PARSE_FAILED"
            rec.error_message = parsed.error_message if parsed else "Parse failed"
            continue

        # Successful, parsed feed.
        rec.status = "DEGRADED" if parsed.degraded else "HEALTHY"
        if parsed.degraded:
            rec.error_code, rec.error_message = "FEED_NOT_WELL_FORMED", "Feed parsed with recoverable XML problems"
        rec.last_success_at_utc = now_s
        rec.feed_title = parsed.feed_title
        entries = parsed.entries[:max_entries]
        rec.items_fetched = len(entries)
        totals["fetched"] += len(entries)
        if res.etag or res.last_modified:
            new_validators[src.id] = {k: v for k, v in (("etag", res.etag), ("last_modified", res.last_modified)) if v}
        else:
            new_validators.pop(src.id, None)

        first_run_for_source = src.id not in baselined
        summary_cap = src.summary_max_chars if src.summary_max_chars is not None else default_summary

        # Baseline: only the newest N entries are kept (flagged backfill); the rest are marked seen.
        keep_ids: set[int] | None = None
        if first_run_for_source:
            order = sorted(range(len(entries)), key=lambda i: _entry_sort_key(entries[i], i), reverse=True)
            keep_ids = set(order[:baseline_n])

        for idx, entry in enumerate(entries):
            item = build_item(entry, src, summary_cap, now_s, now_s,
                              is_backfill=first_run_for_source, baseline=first_run_for_source)
            if item is None:
                continue
            keys = item["_keys"]
            if is_duplicate(keys, seen):
                rec.duplicate_items += 1
                totals["duplicates"] += 1
                continue
            register_keys(keys, seen, now_s)
            if keep_ids is not None and idx not in keep_ids:
                totals["baseline_unarchived"] += 1
                continue
            pub = parse_iso_z(item["published_at_utc"])
            if pub is not None and pub < retention_cutoff:
                totals["too_old"] += 1  # older than the retention window: remembered, not archived
                continue
            item["category_candidates"], item["matched_keywords"] = categoriser.categorise(item["title"], item["summary"])
            item["is_commentary_like"], item["matched_commentary_terms"] = categoriser.classify_headline_style(item["title"])
            new_items.append(item)
            rec.new_items += 1
            if first_run_for_source:
                totals["baseline"] += 1
        baselined.add(src.id)

    # 7-8. Merge into the archive, cluster, apply retention and caps.
    cl = s.raw["clustering"]
    assign_clusters(new_items, sort_items(archive), int(cl["min_tokens"]), float(cl["min_jaccard"]),
                    int(cl["lookback_items"]))
    merged = sort_items(archive + new_items)
    merged = [i for i in merged
              if (parse_iso_z(sort_time(i)) or now) >= retention_cutoff]
    # Per-source T3 cap prevents high-volume Google News feeds from evicting T1/T2 items.
    t3_cap = s.get("retention", "t3_max_items_per_source")
    if t3_cap is not None:
        t3_counts: dict[str, int] = {}
        capped: list[dict] = []
        for it in merged:
            src_obj = it.get("source") or {}
            if src_obj.get("tier") == "T3":
                sid = src_obj.get("source_id", "")
                n = t3_counts.get(sid, 0)
                if n >= int(t3_cap):
                    continue
                t3_counts[sid] = n + 1
            capped.append(it)
        merged = capped
    merged = merged[: int(s.get("retention", "archive_max_items"))]
    seen = prune_seen(seen, now, int(s.get("retention", "seen_id_days")), int(s.get("retention", "seen_id_max")))

    # 9. Persist. Files are written only when content changed, so unchanged cycles cause no Git diff.
    persisted_changed = False
    archive_clean = [{k: v for k, v in it.items() if not k.startswith("_")} for it in merged]
    if archive_clean != archive or not config.archive_path.exists():
        state_store.save_archive(config.archive_path, merged)
        persisted_changed = True
    old_state = state
    if (seen != old_state["seen"] or sorted(baselined) != sorted(old_state["baselined_sources"])
            or not config.state_path.exists()):
        state_store.save_state(config.state_path, seen, sorted(baselined))
        persisted_changed = True
    # HTTP validators are written only alongside other changes, to avoid a commit on every cycle
    # when a server issues a fresh ETag for unchanged content.
    if not config.validators_path.exists() or (persisted_changed and new_validators != validators):
        state_store.save_validators(config.validators_path, new_validators)

    # 10. Status report + public JSON.
    summary = summarise(records)
    exit_code = EXIT_ALL_SOURCES_FAILED if summary["overall_status"] == "FAILED" else EXIT_OK
    last_ok = now_s if summary["overall_status"] != "FAILED" else prev_status.get("last_successful_cycle_at_utc")
    report = {
        "run_at_utc": now_s,
        "last_successful_cycle_at_utc": last_ok,
        "new_items_count": len(new_items),
        "fetched_items_count": totals["fetched"],
        "duplicate_items_count": totals["duplicates"],
        "first_run_baseline_items_count": totals["baseline"],
        "baseline_unarchived_count": totals["baseline_unarchived"],
        "older_than_retention_count": totals["too_old"],
        "persistent_state_changed": persisted_changed,
        **summary,
    }
    export.write_run_report(config, report, records)
    export.build_site_data(config, report, records, merged, generated_at=now)
    return RunResult(exit_code, report, records)


def _entry_sort_key(entry: dict, index: int):
    from btc_news_radar.normalise import parse_pub_date
    pub = parse_pub_date(entry.get("published_raw"), entry.get("published_parsed")) or ""
    # newest first; unknown dates sort after dated ones but keep feed order (earlier index = newer)
    return (1 if pub else 0, pub, -index)
