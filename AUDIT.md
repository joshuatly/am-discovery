# Audit report

Branch `claude/repo-audit`, from `8f3e1c1`. Not pushed or merged.

## Summary

**Result: safe to merge.** 18 code commits, each one fix with a test that fails without it. No
change to the database schema, config format, routes or dependencies, so you can also go back to
the old version. The API differs only where it was wrong: a few HTTP 500s became proper
responses, and watchlist import now rejects invalid values.

The code was in good shape: no known vulnerabilities in the runtime dependencies, no committed
secrets, and the database is fast enough (every page under 60 ms with 20,000 albums). Most
problems were background jobs that failed silently. Nothing here makes the app noticeably faster;
the change that would is proposal 1, which needs your decision.

**Most valuable changes**

| Change | Evidence |
|---|---|
| One album was skipped in every new-release room with over 100 albums (`7b9d28d`) | Live: Apple's own "next page" starts one album earlier than ours. One album missing from the JP room and one from TW; both now load 200 of 200 |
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
- `d14288d`: watchlist import refuses a file with an invalid storefront or status. Files the app
  exported still import, unless the stored values were already invalid.

**Decisions for you** (details under Proposals): 1 threaded Gunicorn: **yes** · 2 container start
without dev tools: **yes** · 3 block writes from other websites: **yes** · 4 backfill script's
default URL: **remove** · 5 faster storefront check: **yes** · 6 more than 200 albums per room:
**yes, to 500** · 7 alerts for albums whose details arrive late: **yes** · 8 pre-orders and
"complete" artists: **your call**.

**Final checks**

| Check | Start | End |
|---|---|---|
| Python tests | 763 passed | 796 passed (Python 3.13 and 3.11) |
| Frontend tests | 527 passed | 542 passed |
| `ruff check`, `ruff format --check` | clean | clean |

Also run: the real app against live Apple Music with a temporary database, and the main frontend
fixes in Chromium. **Not verified:** the Docker image, sending to a real Apprise server, Safari and
Firefox, and a real Chinese/Japanese keyboard (I simulated its events).

---

## Proposals (not implemented)

**1. Let Gunicorn answer requests in parallel. Recommend: yes, first.**
Today one slow Apple or MusicBrainz call blocks every other request, including the Docker health
check. Measured during a 3-second lookup: `/api/system/status` took 2.6 s; with threads, 3 ms. In
`gunicorn.conf.py`: `worker_class = "gthread"`, `threads = 8`, still one worker. `python server.py`
already serves requests in threads, so the code already runs this way in development.

**2. Start the container without installing dev tools. Recommend: yes.**
`entrypoint.sh` uses `uv run`, which downloads pytest and ruff whenever a new container starts. If
PyPI can't be reached, the app doesn't start (reproduced outside Docker with uv in offline mode; it
starts with `--no-dev`). Use `uv run --no-dev` on both lines.

**3. Block writes from other websites. Recommend: yes.**
The app has no login, and any website open in your browser can change its data if it knows the
address: a plain cross-site POST added a watchlist artist. Reject write requests whose `Origin`
is another site. Scripts such as curl send no `Origin` and keep working. Also make `--debug` listen on
`127.0.0.1` only, because Flask's debugger can run code. For a real login, use your reverse proxy.

**4. Remove the default URL in `scripts/backfill_alt_names.py` line 21. Recommend: yes.**
`--api-base` defaults to a specific deployed server, so anyone who runs the script from this public
repo without the option sends changes there. Make the option required.

**5. Use Apple's catalog API for "Check Storefronts". Recommend: yes.**
It downloads a whole web page per storefront: 238 KB and 0.96 s, against 12 KB and 0.15 s from the
API (one album, live). It also shows a timeout as "not available"; show "unknown" instead. That
changes the response, so it needs your decision.

**6. Read more than 200 albums per room. Recommend: yes, up to 500.**
The JP and TW rooms both continue past 200, and the rest is never seen. The first poll would add
many albums at once and might send a burst of alerts.

**7. Alert for albums whose details arrive late. Recommend: yes.**
If Apple doesn't return an album's details at first, the notification scan skips it for having no
release date, and never returns to it (reproduced). The fix needs a `notified_at` column.

**8. Pre-orders keep reopening "complete" artists. Your call.**
An artist with an upcoming release returns to "new release" at every refresh, even right after you
mark them complete (reproduced). I'd count only albums first seen after you set the status.

**Low priority, no action suggested now**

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
- If every storefront fails, the discovery poll still counts as failed and retries in 10 minutes, as
  before. Only partial failures are now tolerated.
- The album page's MusicBrainz lookup waits for the rate limit but doesn't retry, so that it can't hold
  up the single worker for long.
- `API.post` still returns error responses instead of throwing, because its callers read the message.
- No new database index: at 20,000 albums the slowest query measured took 55 ms.
- Live Apple requests were kept to a few dozen, spaced or capped.
