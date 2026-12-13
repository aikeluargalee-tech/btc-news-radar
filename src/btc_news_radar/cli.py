"""Command line: check-config | check-sources | run-once | build-site-data"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone

from btc_news_radar import __version__
from btc_news_radar.config import ConfigError, load_config
from btc_news_radar.feed_parser import parse_feed
from btc_news_radar.health import state_from_parse_error
from btc_news_radar.http_client import HttpClient, build_user_agent
from btc_news_radar.state_store import StateError


def cmd_check_config(args) -> int:
    cfg = load_config(args.root)
    enabled = cfg.enabled_sources
    print(f"Configuration OK: {len(cfg.sources)} sources ({len(enabled)} enabled).")
    for s in cfg.sources:
        flag = "enabled " if s.enabled else "disabled"
        note = f" [{s.status_note}]" if s.status_note else ""
        print(f"  {flag} {s.tier} {s.id}{note}")
    return 0


def cmd_check_sources(args) -> int:
    cfg = load_config(args.root)
    client = HttpClient(cfg.settings.raw["http"])
    base_ua = cfg.settings.get("http", "user_agent")
    rows = []
    for src in cfg.sources:
        row = {"source_id": src.id, "tier": src.tier, "enabled": src.enabled, "url": src.url}
        if not src.enabled:
            row["status"] = src.status_note or "DISABLED"
            rows.append(row)
            print(f"{src.id:28} {row['status']}")
            continue
        res = client.fetch(src.url, None, user_agent=build_user_agent(base_ua))
        row.update(http_status=res.http_status, content_type=res.content_type)
        if res.outcome == "OK":
            parsed = parse_feed(res.body, res.content_type)
            if parsed.ok:
                row.update(status="DEGRADED" if parsed.degraded else "HEALTHY",
                           feed_title=parsed.feed_title, entries=len(parsed.entries))
            else:
                row.update(status=state_from_parse_error(parsed.error_code), error=parsed.error_message)
        else:
            row.update(status=res.outcome, error=res.error_message)
        rows.append(row)
        print(f"{src.id:28} {row['status']:20} http={row.get('http_status')} entries={row.get('entries', '-')}"
              f"  {row.get('error', '') or ''}")
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as fh:
            json.dump({"checked_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                       "results": rows}, fh, indent=1, ensure_ascii=False)
    ok = sum(1 for r in rows if r.get("status") in ("HEALTHY", "DEGRADED"))
    print(f"\n{ok} of {sum(1 for r in rows if r['enabled'])} enabled sources responded with a valid feed.")
    return 0


def cmd_run_once(args) -> int:
    from btc_news_radar.collector import run_once
    cfg = load_config(args.root)
    result = run_once(cfg)
    r = result.report
    print(f"Run complete: overall={r['overall_status']} fetched={r['fetched_items_count']} "
          f"new={r['new_items_count']} duplicates={r['duplicate_items_count']} "
          f"baseline={r['first_run_baseline_items_count']} "
          f"sources healthy/degraded/failed={r['healthy_sources_count']}/{r['degraded_sources_count']}/{r['failed_sources_count']}")
    for rec in result.records:
        if rec.enabled and rec.status not in ("HEALTHY", "UNCHANGED_304"):
            print(f"  ! {rec.source_id}: {rec.status} {rec.error_message or ''}")
    return result.exit_code


def cmd_build_site_data(args) -> int:
    from btc_news_radar.export import build_from_disk
    cfg = load_config(args.root)
    docs = build_from_disk(cfg)
    print(f"Wrote {len(docs)} files to {cfg.site_data_dir}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="btc_news_radar", description="BTC News Radar one-shot collector")
    p.add_argument("--version", action="version", version=f"btc-news-radar {__version__}")
    p.add_argument("--root", default=".", help="project root (default: current directory)")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("check-config", help="validate config/settings.yaml and config/sources.yaml").set_defaults(fn=cmd_check_config)
    cs = sub.add_parser("check-sources", help="live-test every enabled source (read-only)")
    cs.add_argument("--json-out", help="also write results to this JSON file")
    cs.set_defaults(fn=cmd_check_sources)
    sub.add_parser("run-once", help="run one collection cycle and exit").set_defaults(fn=cmd_run_once)
    sub.add_parser("build-site-data", help="regenerate site/data from committed archive + last run").set_defaults(fn=cmd_build_site_data)
    args = p.parse_args(argv)
    try:
        return args.fn(args)
    except (ConfigError, StateError) as exc:
        print(f"FATAL: {exc}", file=sys.stderr)
        return 3
    except Exception as exc:  # honest non-zero exit for anything unexpected
        print(f"FATAL: unexpected {type(exc).__name__}: {exc}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
