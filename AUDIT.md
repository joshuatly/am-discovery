# Audit — working notes

Branch `claude/repo-audit`, from `8f3e1c1`. Status: `todo` / `done` / `proposal` / `dropped`.

## Baseline (before any change)

| Check | Result |
|---|---|
| `uv run pytest` | 763 passed |
| `npm test` (frontend) | 527 passed, 12 suites |
| `ruff check` / `ruff format --check` | clean / 40 files formatted |
| Type checker / build | none configured |
| `pip-audit` (runtime deps) | no known vulnerabilities |
| `npm audit` (dev-only deps) | 24 (5 high, 19 moderate) |

## Findings, ranked by value against risk

| # | Finding | Reproduced | Status |
|---|---|---|---|
| 1 | Filtering the watchlist page makes other pages think the filtered-out artists are unwatched; clicking Watch then overwrites their preferred storefront | code + test | todo |
| 2 | An artist refresh that got no data from Apple is recorded as a success, so it is skipped for 7 days | yes | todo |
| 3 | One invalid MusicBrainz artist ID blocks the release scan for every artist, forever | yes | todo |
| 4 | A broken `config.json`, or a null/0 interval, kills a scheduler thread until restart or makes it loop with no delay | yes | todo |
| 5 | One storefront or album that fails to parse aborts the whole discovery poll | yes | todo |
| 6 | Notification scan window uses the current interval, not the last scan time: changing the interval repeats or skips alerts | test | todo |
| 7 | Searching on New Releases drops the Watched filter, and the search box loses focus mid-typing | browser | todo |
| 8 | Year-only dates (documented by Apple) show "Invalid Date"; dates show a day early west of UTC | test | todo |
| 9 | Failed saves (PATCH/PUT) are shown as saved | test | todo |
| 10 | Artist page "Fetch" re-renders 5 s later over whatever page you moved to | test | todo |
| 11 | `config.json` is truncated in place while saving; readers and crashes can see a partial file | test | todo |
| 12 | Watch fails with HTTP 500 when the artist has no stored URL | yes | todo |
| 13 | Enabling MusicBrainz seeding in Settings does nothing until restart; repeated "Scan now" runs overlapping scans | yes | todo |
| 14 | `--debug` runs every scheduler twice (reloader parent and child) | run | todo |
| 15 | Watchlist import accepts any `preferred_source`, which is later rendered as HTML | yes | todo |
| 16 | On-demand MusicBrainz lookups skip the 1 req/s limiter; `/lookup` returns 500 on an Apple 429 | yes | todo |
| 17 | "Fetch" on the artist page never stores `music_video_count` | test | todo |
| 18 | Docs: wrong `mb_scan_enabled` default, missing event type / route | read | todo |
