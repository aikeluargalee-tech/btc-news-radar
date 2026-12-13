# Operations guide

## Day to day

Nothing is required. Glance at the dashboard header: HEALTHY/DEGRADED and *Fresh* is normal. If it says
*Stale* or *FAILED*, open GitHub → **Actions** → **Refresh and deploy** and read the newest run.

## Workflow summary (`.github/workflows/refresh-and-deploy.yml`)

Triggers: every 15 minutes (`7,22,37,52 * * * *` UTC, best-effort), manual *Run workflow*, and a push to `main`
(except pushes that only touch `data/`).

| Job | Permissions | What it does |
|---|---|---|
| `refresh` | `contents: write` | install pinned deps → `check-config` → download last published health JSON (for "last success" times) → `run-once` → commit `data/` **only if it changed** → `build-site-data` → check site files → upload Pages artifact |
| `deploy` | `pages: write`, `id-token: write` | publish that same artifact with the official Pages action, in the `github-pages` environment |

* Uses only the built-in `GITHUB_TOKEN`. No personal access token, no secrets.
* `concurrency: refresh-and-deploy` with `cancel-in-progress: false`: runs queue, a running refresh is never cancelled.
* Timeouts: 10 minutes per job.
* A source failing ⇒ degraded dashboard, green run. **No source reachable** ⇒ dashboard still published (shows FAILED) but the run is marked red so you are notified. Fatal config/state error ⇒ red run, nothing published.
* The bot's data commit does not trigger another run (GitHub does not run workflows for `GITHUB_TOKEN` pushes). The run itself deploys its own artifact.

### Pinned actions

| Action | Version | Commit SHA |
|---|---|---|
| actions/checkout | v7.0.1 | `3d3c42e5aac5ba805825da76410c181273ba90b1` |
| actions/setup-python | v7.1.0 | `6d4fd22b20465ccc0f7354476588e8df7c9ca0e0` |
| actions/upload-pages-artifact | v5.0.0 | `fc324d3547104276b827a68afc52ff2a11cc49c9` |
| actions/deploy-pages | v5.0.1 | `368f82528645a54fb793d4d04e342629a3f51346` |

SHAs were read from the actions' public Git tags on 12 Dec 2026. To update: look up the new tag's commit
(`git ls-remote --tags https://github.com/actions/checkout.git`), replace the SHA and the version comment, and run the
workflow manually. The test suite refuses any action that is not pinned to a 40-character SHA.

## Retention and size

90 days / 3,000 items in the archive; 120 days / 20,000 keys of duplicate-detection memory. The committed JSON is
roughly 0.5–1.5 MB. Git history keeps older versions (see README).

## Why Git is not committed every 15 minutes

Status, timestamps and source health are generated for the Pages artifact only. Persistent files are rewritten only
when their content changes (new items, pruning, seen-state). HTTP validators (ETag/Last-Modified) are saved only
together with other changes so servers that issue a fresh ETag every time cannot cause constant commits.

## Resetting

* *Start fresh:* delete the three JSON files under `data/` (keep the folders) and commit. The next run re-creates a baseline.
* *Corrupt state:* the collector stops with `FATAL: Cannot read …` rather than overwrite. Restore the file from Git history.
