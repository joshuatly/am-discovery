# Audit report

Branch `claude/repo-audit`, from `8f3e1c1`.

## Summary

**Result: safe to merge.** 18 fixes from the audit plus 5 approved proposals, each in its own
commit with a test that fails without it. No change to the config format, routes or dependencies.
The API differs only where it was wrong: a few HTTP 500s became proper responses, and watchlist
import now rejects invalid values.

**The database schema goes from v18 to v19** (one new column). The Docker entrypoint migrates by
itself; otherwise run `uv run python migrate.py`. To go back to the old version, run
`PRAGMA user_version = 18` on the database first. I tested both directions.

The code was in good shape: no known vulnerabilities in the runtime dependencies, no committed
secrets, and the database is fast enough (every page under 60 ms with 20,000 albums). Most
problems were background jobs that failed silently.

**Most valuable changes**

| Change | Evidence |
|---|---|
| One album was skipped in every new-release room with over 100 albums (`7b9d28d`) | Live: Apple's own "next page" starts one album earlier than ours. One album was missing from the JP room and one from TW |
| Rooms were cut off at 200 albums (`b2ab76c`) | Live: TW now loads 423 albums and JP 426 |
| One slow Apple lookup held up the whole app (`68edc20`) | Measured: another request took 2.6 s before, 3 ms now |
| Filtering the watchlist made other artists look unwatched; clicking Watch then overwrote their preferred storefront (`b38985e`) | Browser, before/after: "☆ Watch" → "⭐ Watching" |
| A failed artist refresh counted as done, hiding the artist for 7 days (`3f64a35`) | Test |
| One bad storefront, album, MusicBrainz ID or config value could stop a background job, some until restart (`3069e53`, `e608177`, `0b2efe1`) | Reproduced on the old code |
| Typing in the search box was cut off after a pause, which also cancels Chinese/Japanese input (`b95501f`) | Browser: typing "unc", pause, "harted" gave "unc", now "uncharted" |

**Please look at these commits**

- `3f64a35`: artists that fail to refresh now appear as failed in the batch log and notification, and
  are retried after 6 hours. You may see failures that used to be hidden.
- `7b9d28d`: I changed an existing test, which expected the wrong page offset (101, now 100).
- `ca8df86`: `config.json` is now replaced in one step instead of rewritten in place. It handles the
  Docker symlink and single-file mounts, but I tested those cases without Docker.
- `b2ab76c`: the first poll after the update fetches details for up to 300 more albums per storefront,
  and may send alerts for recent releases by watched artists that were missed before.
- `d14288d`: watchlist import refuses a file with an invalid storefront or status. Files the app
  exported still import, unless the stored values were already invalid.

**Final checks**

| Check | Start | End |
|---|---|---|
| Python tests | 763 passed | 806 passed (Python 3.13 and 3.11) |
| Frontend tests | 527 passed | 542 passed |
| `ruff check`, `ruff format --check` | clean | clean |

Also run: the real app against live Apple Music with a temporary database, the main frontend fixes in
Chromium, 600 parallel reads and writes, and the container's entrypoint with no network.
**Not verified:** the built Docker image (its base image couldn't be downloaded here), sending to a
real Apprise server, Safari and Firefox, and a real Chinese/Japanese keyboard (I simulated its events).

---

## Proposals and decisions

| # | Proposal | Decision |
|---|---|---|
| 1 | Let Gunicorn answer requests in parallel | done `68edc20` |
| 2 | Start the container without installing dev tools | done `edf55fe`: with PyPI unreachable, a new container didn't start; now it does |
| 3 | Block writes from other websites | not needed: local tool, external access goes through Cloudflare Access |
| 4 | Remove the default server address in `scripts/backfill_alt_names.py` | done `1364c3a`: `--api-base` is required |
| 5 | Use Apple's catalog API for "Check Storefronts" | not now; the endpoint changes are written up outside the repo |
| 6 | Read more than 200 albums per room | done `b2ab76c`: up to 500, which is where Apple stops |
| 7 | Alert for albums whose details arrive late | done `68ba59e` |
| 8 | Pre-orders set a "complete" artist to "new release" | intended behaviour, no change |

**Low priority, no action suggested now**

- If Apple can't be reached at all during a discovery poll, the next try is a full interval later (a day by
  default). The "discovery failed" alert is sent. Retrying sooner would repeat that alert, so it needs a
  decision.
- `npm audit` lists 24 issues (5 high), all in test tools that never ship. Fixing most needs jest 30.
- Startup waits for an Apple token: 2 s normally, up to about 20 s if Apple is down.
- `server.py` and `api_artists.py` build the album record in two near-identical copies, which caused
  finding 17. Merge them the next time either changes.
- Clicking Watch inside an album reloads the album and repeats its lookups.
- On Windows, a `config.json` with Chinese or Japanese text may make `cors_proxy` be ignored:
  `client._load_cors_proxy` doesn't open it as UTF-8. Not reproduced.

---

## Findings

| # | Finding | Status |
|---|---|---|
| 0 | Second page of a room starts one album too late | done `7b9d28d` |
| 1 | Watchlist filters make other artists look unwatched | done `b38985e` |
| 2 | A failed artist refresh is recorded as a success | done `3f64a35` |
| 3 | One rejected MusicBrainz ID blocks the seeding scan | done `0b2efe1` |
| 4 | A broken config or a null/zero interval stops the schedulers, or makes them loop without a pause | done `e608177` |
| 5 | One storefront or album that fails to parse aborts the discovery poll | done `3069e53` |
| 6 | Changing the notification scan interval repeats or skips alerts; blank artist names | done `e12f804` |
| 7 | Search loses focus, input being composed, and the Watched filter; query shown as HTML | done `b95501f` |
| 8 | Year-only dates show "Invalid Date"; dates a day early in the Americas | done `cb05f1a` |
| 9 | Rejected saves are shown as saved | done `cf8e5cd` |
| 10 | Fetch on an artist page takes over the page you moved to | done `014b4e7` |
| 11 | `config.json` can be read or left half-written | done `ca8df86` |
| 12 | Watch fails with HTTP 500 for an artist with no stored URL | done `d14288d` |
| 13 | Enabling seeding in Settings does nothing until restart; scans can overlap | done `e1485f4` |
| 14 | `--debug` runs every background job twice | done `16405cd` |
| 15 | Watchlist import accepts any storefront text, later shown as HTML | done `d14288d` |
| 16 | Album lookups skip the MusicBrainz rate limit; an Apple rate limit gives HTTP 500 | done `ad3f146` |
| 17 | Music video count not stored by Fetch, and reset to 0 by a failed refresh | done `7445c04`, `41bdce8` |
| 18 | Docs: seeding default, missing event and route, Gunicorn port | done `e376ee9`, `997b07f` |

**Checked and fine:** database speed and indexes, SQL injection, HTML from Apple (sanitised), committed
secrets, known vulnerabilities in runtime dependencies.

## Decisions

- `7445c04` introduced a regression that I found while reviewing: a failed Fetch would reset a stored
  music video count. `41bdce8` fixes that, and the same older bug in the watchlist refresh.
- If every storefront hits an unexpected error, the discovery poll still counts as failed and retries in 10
  minutes, as before. Only partial failures are now tolerated.
- Proposal 7 stores when a release date arrived (`release_date_added_at`) instead of a "notified" flag, so
  existing albums can't trigger alerts after the upgrade.
- The album page's MusicBrainz lookup waits for the rate limit but doesn't retry, so that the
  page isn't left waiting.
- `API.post` still returns error responses instead of throwing, because its callers read the message.
- No new database index: at 20,000 albums the slowest query measured took 55 ms.
- Live Apple requests were kept to about 150 in total, spaced or capped.
