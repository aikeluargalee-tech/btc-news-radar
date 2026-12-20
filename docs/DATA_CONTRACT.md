# Data contract — schema_version 1.0

Published at `https://<owner>.github.io/btc-news-radar/data/<file>`. Machine-readable schema:
[schemas/btc_news_radar_v1.schema.json](schemas/btc_news_radar_v1.schema.json). The test suite validates every
generated file against it. A breaking change requires incrementing `schema_version`.

General rules: timestamps are UTC ISO-8601 with `Z`; missing values are `null` or `[]`, never invented;
provenance travels with every item.

## Files

| File | Purpose |
|---|---|
| `latest_news.json` | `schema_version`, `generated_at_utc`, `collector_status`, `last_successful_cycle_at_utc`, `sorted_by`, `item_count`, `items[]` (newest 100) |
| `news_archive.json` | `schema_version`, `generated_at_utc`, `retention_days`, `item_count`, `sorted_by`, `items[]` (≤ 90 days, ≤ 3,000) |
| `collector_status.json` | run-level status, counts, `stale_warning`, `message` |
| `source_health.json` | `sources[]`: one record per configured source (disabled ones included) |

`sorted_by` = `published_at_utc`, else `first_seen_at_utc`, newest first. The two are never mixed up inside an item.

## Item

| Field | Meaning |
|---|---|
| `item_id` | `sha256:` + SHA-256 of the primary dedup key (source GUID → canonical URL → source+title). Stable across fetches. |
| `source` | `{source_id, name, tier, type, feed_url}`. Tier: T1 official, T2 publisher, T3 discovery/aggregator. A provenance label, **not** a truth rating. |
| `source_item_id` | GUID from the feed, if any |
| `title`, `summary`, `publisher`, `author` | As supplied by the feed. `summary` is plain text, capped (350 chars), `null` for Google News. For Google News `publisher` is the outlet named in the feed. |
| `original_url`, `canonical_url` | As given / with fragment and tracking parameters removed, host lower-cased. Google News links are Google redirect URLs. |
| `published_at_raw` | The feed's own date string, untouched |
| `published_at_utc` | Parsed UTC time, or `null` if absent/unsafe to parse. Never replaced by collection time. |
| `first_seen_at_utc` | When this collector first saw the item |
| `fetched_at_utc` | When it was fetched in the run that first saw it |
| `feed_categories` | Tags supplied by the feed |
| `category_candidates`, `matched_keywords`, `category_origin` | Keyword **heuristics** (`"rule_based_heuristic"`). Not analysis, not a signal. `GENERAL_UNCLASSIFIED` if nothing matched. |
| `is_commentary_like`, `matched_commentary_terms` | Optional non-destructive keyword hint for speculation/opinion phrases in the headline (e.g. `could`, `price prediction`, `ahead of`), unless a decision-maker override term (e.g. `Powell`, `Fed Chair`, `Lagarde`) also appears. Items are **never** deleted or hidden; the dashboard lets you filter them. |
| `related_cluster_id` | Conservative headline-similarity group id or `null`. Items in one cluster are *not* independent confirmations (they may be syndicated). Nothing is merged or deleted. |
| `is_backfill`, `first_run_baseline` | `true` for items loaded in a source's first-run baseline (up to 20 newest). Treat them as background, not as new developments. |
| `verification_status` | always `NOT_VERIFIED_BY_COLLECTOR` |
| `ai_review_status` | `NOT_REVIEWED` (reserved for downstream use) |
| `parse_status` | `PARSED` |

Categories: `BTC_MARKET, ETF_INSTITUTIONAL, MACRO_POLICY, MACRO_DATA_RELEASE, REGULATION_LEGAL,
EXCHANGE_COUNTERPARTY, STABLECOIN_LIQUIDITY, CUSTODY_CYBERSECURITY, PROTOCOL_QUANTUM_SECURITY,
WHALE_TREASURY_FLOWS, GEOPOLITICAL_SYSTEMIC, CRYPTO_INDUSTRY, GENERAL_UNCLASSIFIED`.

## collector_status.json

`overall_status` is `HEALTHY` (all enabled sources fine), `DEGRADED` (some failed/degraded) or `FAILED` (no source
could be retrieved). `new_items_count == 0` on a healthy run means *nothing new appeared in the monitored feeds*;
it is not a statement about the market. `last_successful_cycle_at_utc` is `null` if none has ever been recorded.
`stale_warning` is computed at generation time; the dashboard recomputes freshness in the browser.
`workflow_run_url` is filled only when running inside GitHub Actions.

## source_health.json record

`source_id, name, tier, enabled, feed_url, feed_title, status, last_attempt_at_utc, last_success_at_utc,
last_http_status, items_fetched, new_items, error_code, error_message`.

Statuses: `HEALTHY`, `UNCHANGED_304` (successful, nothing changed), `DEGRADED`, `FAILED_NETWORK`, `FAILED_HTTP`,
`SOURCE_BLOCKED`, `SOURCE_FORMAT_ERROR`, `PARSE_FAILED`, `DISABLED_PENDING_REVALIDATION`, `DISABLED`, `NOT_CHECKED`.
A failed source is never shown as an empty feed.

## Guidance for downstream agents

Do not treat category hints as verified truth, treat reposts as independent confirmation, invent missing details,
or issue trading instructions from news alone.

## Persistent (committed) files — internal, may change with a `schema_version` bump

`data/archive/news_archive.json` (items), `data/state/collector_state.json` (seen-key hashes, baselined sources),
`data/state/source_validators.json` (ETag / Last-Modified). Consumers should use the published `site/data` files instead.
