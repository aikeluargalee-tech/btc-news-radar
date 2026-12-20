# BTC News Radar

A small, free, **public** news-feed collector for a Bitcoin spot swing trader.
It checks a fixed list of public RSS/Atom feeds every ~15 minutes, remembers what it has already seen, and
publishes a read-only dashboard plus four JSON files that other tools (Hermes / OpenBot, later) can read.

## What it does — and does not do

| It does | It does not |
|---|---|
| Collect headlines, links, timestamps and a short snippet from public feeds | Verify claims, read full articles, or judge importance |
| Keep source and time provenance for every item | Say whether news is bullish/bearish, or tell you to buy, sell or hold |
| Show which feeds are healthy, degraded or failing | Collect X/Twitter, send Telegram messages, touch exchanges or wallets |
| Tag items with *keyword-match hints* (clearly labelled as heuristics) | Run 24/7 or in real time — GitHub's schedule is best-effort |

Nothing here is a trading signal. It is a reader that helps you notice that *something new appeared* so you (or a
separate analyst) can look at it.

## How it works

```
GitHub Actions (every ~15 min, or manual)
   │  1. run ONE Python collection cycle      python -m btc_news_radar run-once
   │  2. commit changed JSON state to the repo  (data/…, only when something changed)
   │  3. build the static site                site/ + site/data/*.json
   ▼
GitHub Pages  →  https://<owner>.github.io/btc-news-radar/   (dashboard + JSON files)
```

* **Python collector** (`src/btc_news_radar/`): fetch → parse → normalise → de-duplicate → save → export, then exits. No server, no database, no background process.
* **Persistent state** is plain JSON committed to the repo (`data/archive/news_archive.json`, `data/state/*.json`).
* **Dashboard** (`site/`) is static HTML/CSS/JavaScript with no third-party code, fonts or trackers.
* Every run publishes fresh status/health to Pages, but Git only gets a commit when the saved state really changed.

## ⚠️ This repository is public

GitHub Pages on a free GitHub account requires a **public** repository. That means the source code, the committed
JSON state, the dashboard and all collected headlines/links are visible to anyone on the internet, and they remain
in Git history forever. Only public headline metadata is stored. Never add passwords, API keys, cookies, `.env`
files or personal data.

Removing old items from the current JSON files (retention pruning) does **not** erase them from earlier Git
history. This project never rewrites history.

If you later make the repository private, GitHub Pages stops being available on the free plan. Do not do that
without deciding how you will host the dashboard.

## Publishing it (after you have reviewed it)

Nothing has been pushed or deployed yet. When you approve:

```powershell
cd path\to\btc-news-radar
git init -b main            # skip if already initialised
git add .
git status                  # review the file list: no .env, no .venv, no site/data
git commit -m "BTC News Radar V1.0"
gh repo create btc-news-radar --public --source . --push
```

Then, once, in the GitHub website:

1. Open the repository → **Settings → Pages**.
2. Under **Build and deployment → Source**, choose **GitHub Actions**.
3. Open the **Actions** tab → **Refresh and deploy** → **Run workflow** (branch `main`).
4. When the *deploy* job finishes, its summary shows the dashboard URL
   (`https://<your-github-name>.github.io/btc-news-radar/`).

Optional but recommended: some official feeds (BLS, SEC) refuse anonymous clients. In
**Settings → Secrets and variables → Actions → Variables**, add a **repository variable** named
`BTC_NEWS_RADAR_CONTACT` containing an email address or URL you are happy to share with those sites. It is added to
the collector's User-Agent header. It is never written to the repo or the dashboard.

## Running a manual refresh

GitHub → **Actions** → **Refresh and deploy** → **Run workflow** → **Run workflow** (green button).

## Checking that it is working

* **Dashboard header:** shows HEALTHY / DEGRADED / FAILED, the last successful cycle (Malaysia time + UTC) and a
  *Fresh / Delayed / Stale* label (30 min / 60 min thresholds). A warning appears if data is stale.
* **Source monitor** (bottom of the dashboard): each feed's status, last success time, last HTTP code and error.
* **GitHub → Actions:** a green tick means the cycle completed. A **red cross** means a fatal error *or* that no
  source at all could be reached (the dashboard is still published and says FAILED). Click the run → the
  *refresh* job → expand the failing step to read the log.
* **Is the schedule on?** Actions tab → *Refresh and deploy* → if you see "This scheduled workflow is disabled",
  click **Enable workflow**.

### Limits of GitHub's schedule — please read

* Scheduled runs are **best-effort**. GitHub may delay them at busy times or skip some. Do not treat this as real time.
* GitHub **automatically disables scheduled workflows in a public repository after 60 days without repository
  activity.** This project's own data commits are repository activity, so it normally keeps itself alive while
  news is flowing, but do not rely on it: check the Actions tab now and then, and re-enable if needed.
* Scheduled workflows only run from the default branch (`main`).

## Public JSON endpoints (for Hermes / OpenBot later)

| File | Contents |
|---|---|
| `https://<owner>.github.io/btc-news-radar/data/latest_news.json` | newest 100 items |
| `https://<owner>.github.io/btc-news-radar/data/news_archive.json` | all retained items (≤ 90 days, ≤ 3,000 items) |
| `https://<owner>.github.io/btc-news-radar/data/collector_status.json` | overall status, counts, last successful cycle |
| `https://<owner>.github.io/btc-news-radar/data/source_health.json` | one record per source |
| `https://<owner>.github.io/btc-news-radar/data/news_events.json` | V1.1 deterministic P0–P3 triaged events & lifecycle states |

### V1.1 additions (deterministic triage & expanded official feeds)

* **New risk categories:** `PROTOCOL_QUANTUM_SECURITY` and `WHALE_TREASURY_FLOWS` alongside expanded institutional forced-selling keywords.
* **Verified feeds added:** Bitcoin Core releases, Bitcoin Optech, NIST post-quantum news, CISA cybersecurity advisories, Coinbase Status, Kraken Status, plus Google News protocol/quantum and treasury/forced-selling streams.
* **Event triage & lifecycle (`src/btc_news_radar/events.py`):** groups related items into canonical events persisted in `data/state/event_lifecycle.json`, assigns deterministic urgency (`P0_CRITICAL`..`P3_INFO`), provenance (`T1_OFFICIAL`, `T2_ESTABLISHED`, `T3_DISCOVERY_UNCORROBORATED`), and tracks `DETECTED` -> `TRACKING` -> `CORROBORATED` -> `RESOLVED_QUIET` (after 48h without updates). Zero social scraping, zero paid AI calls, zero impact on CORTEX-BTC.

Every document carries `"schema_version": "1.0"`. Field definitions: [docs/DATA_CONTRACT.md](docs/DATA_CONTRACT.md);
machine-checkable schema: [docs/schemas/btc_news_radar_v1.schema.json](docs/schemas/btc_news_radar_v1.schema.json).
A consumer must not treat category hints as verified facts, nor syndicated copies as independent confirmation.

## Changing sources

Edit `config/sources.yaml` (GitHub's web editor works: open the file → pencil icon → *Commit changes*).

* **Disable a source:** set `enabled: false` for it.
* **Edit a Google News search:** change its `query:` text — URL-encoding is done for you.
* **Add a feed:** copy an existing block, give it a new unique `id` (lowercase, digits, `_`), a `tier` (T1 official,
  T2 publisher, T3 discovery), `type`, `url`, and set `enabled: true`.
* Set `summary_max_chars: 0` if you do not want to keep snippets for a source.

A bad edit is caught by `check-config` (it runs first in every workflow run) and the run fails loudly instead of
publishing garbage. Details and the live validation record: [docs/SOURCE_REGISTRY.md](docs/SOURCE_REGISTRY.md).

## Running locally (Windows PowerShell)

```powershell
cd btc-news-radar
py -3.12 -m venv .venv            # Python 3.11+ works
.\.venv\Scripts\python -m pip install -e ".[dev]"
.\.venv\Scripts\python -m btc_news_radar check-config     # validate the YAML
.\.venv\Scripts\python -m btc_news_radar check-sources    # live-test each feed (changes nothing)
.\.venv\Scripts\python -m btc_news_radar run-once         # one real cycle (writes data/ and site/data/)
.\.venv\Scripts\python -m btc_news_radar build-site-data  # rebuild site/data from saved state
.\.venv\Scripts\python -m pytest                          # automated tests (no internet needed)
cd site; ..\.venv\Scripts\python -m http.server 8000      # then open http://localhost:8000/
```

`run-once` exit codes: `0` completed (healthy or degraded), `2` no source reachable (output still written),
`3` fatal configuration/state error.

Local test runs change `data/` — before you publish, restore the clean baseline state with `git checkout -- data`
if you have run the collector on your laptop and do not want that data committed.

## Updating dependencies safely

Dependencies are pinned to exact versions in `pyproject.toml` (the only dependency list). To update: change the
version numbers, run `pip install -e ".[dev]"` and `pytest` locally, and push only if the tests pass.
GitHub Actions are pinned to full commit SHAs in `.github/workflows/refresh-and-deploy.yml` with the version in a
comment; see [docs/OPERATIONS.md](docs/OPERATIONS.md) for how to update them.

## Known limitations

* Feed coverage is partial. It is not the whole market, and not X.
* Google News links are Google redirect links; the original publisher URL is not available without scraping, which is not done.
* Schedule is best-effort (see above). Zero new items means *nothing new appeared in these feeds*, not that nothing happened.
* Some official feeds block anonymous clients (see `docs/SOURCE_REGISTRY.md`). Blocks are reported, never bypassed.
* Source "last success" times survive across runs by reading the previously published `source_health.json` from Pages; after a fresh deployment where Pages has never been published, they start empty.
* Titles are stored as given; snippets are capped (350 chars) and disabled for Google News.
* Every enabled source is fetched on every scheduled run; there is no per-source polling interval (the setting was removed so the config cannot promise something the code does not do).
* The first run per source stores up to 20 newest items as *baseline* (flagged `is_backfill`). Older entries in that first fetch are remembered as "seen" but not shown.

## Troubleshooting

| Symptom | What to do |
|---|---|
| Dashboard says Stale | Actions tab: is the workflow enabled and succeeding? Run it manually. |
| A source shows `SOURCE_BLOCKED` / HTTP 403 | The publisher refuses this client. Set the `BTC_NEWS_RADAR_CONTACT` variable (above); if it persists, disable the source. Do not try to evade it. |
| A source shows `HTTP_429` | Publisher rate-limit; it clears by itself. Nothing to do. |
| Workflow red, log says `FATAL: …` | Config or state file problem; the message names the file. Fix the YAML or restore the JSON from Git history. |
| Pages shows 404 | Settings → Pages → Source must be **GitHub Actions**; then re-run the workflow. |
| Push rejected in the workflow | Another run changed data at the same moment; the workflow retries once with a rebase. Re-run it manually if it still fails. |
