# Source registry and live validation

Registry file: `config/sources.yaml` (schema checked by `python -m btc_news_radar check-config`).
Each source has: `id`, `name`, `tier`, `type`, `url` (or `query` for Google News), `enabled`,
`poll_interval_minutes`, `category_hints`, `summary_max_chars`.

Tiers are provenance labels, not truth ratings: **T1** official/primary, **T2** established publisher,
**T3** discovery/aggregator (Google News — leads, not proof). **T4** (social/manual, e.g. X) is never collected
automatically and the config validator rejects it.

`category_hints` is stored in the registry as documentation of each source's purpose; item categories are assigned
only from keyword matches in the headline/snippet.

## Live validation — 12 Dec 2026 (from a Windows laptop, no contact string configured)

Command: `python -m btc_news_radar check-sources`. Raw result: [source_validation_2026-12-12.json](source_validation_2026-12-12.json).

| Source ID | Result | HTTP | Entries | Notes |
|---|---|---|---|---|
| `fed_all_releases` | HEALTHY | 200 | 20 | "FRB: Press Release - All Releases" |
| `fed_monetary_policy` | HEALTHY | 200 | 15 | "FRB: Press Release - Monetary Policy" |
| `bls_latest_numbers` | **SOURCE_BLOCKED** | 403 | – | BLS refused the anonymous client. **Not bypassed.** Set `BTC_NEWS_RADAR_CONTACT` (see README) and re-check; otherwise it stays visible as failed on the dashboard. |
| `sec_press_releases` | HEALTHY | 200 | 25 | Worked without a contact string in this test. SEC fair-access rules may change; blocks are reported. |
| `cftc_press_releases` | **DISABLED_PENDING_REVALIDATION** | – | – | The official CFTC RSS directory page (`/RSS/index.htm`) loaded but exposed no feed links that could be verified. An older URL (`/RSS/RSSGP/rssgp.xml`) returned a feed, but per the specification it is not enabled until the official directory confirms it. |
| `coindesk_all` | HEALTHY | 200 | 25 | A later run in the same session received one HTTP 429 (rate limit) from CoinDesk — shown as FAILED_HTTP for that cycle, then recovers. |
| `theblock_all` | HEALTHY | 200 | 20 | |
| `gn_btc_breaking` | HEALTHY | 200 | 100 | |
| `gn_btc_etf_institutional` | HEALTHY | 200 | 100 | |
| `gn_crypto_exchange_risk` | HEALTHY | 200 | 100 | |
| `gn_crypto_regulation` | HEALTHY | 200 | 100 | |
| `gn_macro_fed` | HEALTHY | 200 | 100 | |
| `gn_stablecoin_liquidity` | HEALTHY | 200 | 100 | |
| `gn_geopolitical_financial` | HEALTHY | 200 | 100 | |

12 of 13 enabled sources returned a valid feed; 1 was blocked; 1 is disabled pending revalidation.

> This validated the feeds **from this laptop**. GitHub's cloud runners use different network addresses and some
> publishers treat them differently, so results on GitHub may differ. The dashboard's Source monitor shows the real picture.

## Google News notes

* URLs are built as `https://news.google.com/rss/search?q=<encoded query>&hl=en-US&gl=US&ceid=US:en`.
* Item links are Google redirect URLs. The outlet name comes from the feed's `<source>` element and the trailing
  " - Outlet" is part of the headline. No attempt is made to resolve the original article.
* Summaries are disabled for these feeds (they only repeat the headline and outlet).
