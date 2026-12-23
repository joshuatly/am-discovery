# Simplification report

Branch `claude/simplify-repo`, from `bdefa64`. Local only: nothing pushed or merged.

**Result:** 20 simplifications, one per commit, with no intended change in behaviour. App code is 616 lines
shorter (885 added, 1,501 removed). API routes, config format, stored data and page output are the same.

**What got simpler**

| Area | Before → after | Commit |
|---|---|---|
| Stored album record | Built by hand in 3 places, which AUDIT.md blamed for an earlier bug → `client.album_metadata()` and `artist_album_record()` | `bb1df17` |
| List pages | 9 hand-written filter and sort rows → `filterRow()`; buttons now say what they change instead of passing 6–7 positional arguments | `2dbf3b8` |
| Album modal | One 593-line function → load, header, actions, suggestions | `2b5ce20`, `b584a4a` |
| Apple Music parsing | Artwork, artist, release and page parsing each written 2–7 times → once | `98d405c`, `494540c` |
| Album list and search | The same query twice → one | `493e757`, `e093809` |
| Settings | Each number setting named in 3 places → declared once | `402ca1a` |
| Artist pages | A–Z index, inline editor and avatar copied 2–4 times → shared | `d1279c2`, `fda85f8`, `4113ac1` |
| Config defaults | 28 fallbacks that never applied, some contradicting the real default → removed | `37076aa` |
| Dead code | 6 functions, 1 option, 1 constant, 1 dev dependency, a few frontend leftovers | `db7e922`, `d207c34`, `69ebef3` |

**Please check these yourself**

- `2b5ce20`: large diff, but almost all moved code. Use `git show --color-moved 2b5ce20`.
- `bb1df17`: decides what is written to the database. Its tests pin the full records and passed on the old code.
- `493e757`, `37076aa`: I edited existing tests here, because `search_albums` is gone and one fake config was incomplete.
- `494540c`, `f5e6817`: the only known differences. A page that can't be parsed now logs its traceback, and
  `cors_proxy` is read as UTF-8 on Windows.

**Needs your decision** (not changed)

| # | Proposal | Why |
|---|---|---|
| 1 | **Bug:** wait for the watchlist before drawing the album's Watch button | Opening an album link directly can show "☆ Watch" for a watched artist, and clicking it *removes* them from the watchlist. Reproduced in Chromium with metadata source Off |
| 2 | **Bug:** return no music video count when a lookup fails | A failed refresh still resets the stored count to 0. AUDIT.md finding 17 fixed only one of the two failure paths. Reproduced |
| 3 | Load the storefront config in one place and drop `state.discoveryStorefronts` | Removes the "recurring bug" described in CLAUDE.md. Visible effect: the New Releases subtitle updates right after saving Settings, not after a reload |
| 4 | Remove the package build and the `am-discovery` / `am-server` commands, or fix them | The built wheel contains only `client.py` and `main.py`, so neither command can start |

**Checks**

| Check | Start | End |
|---|---|---|
| Python tests | 806 passed | 806 passed (11 removed with dead code, 11 added) |
| Frontend tests | 542 passed | 546 passed (1 removed with dead code, 5 added) |
| `ruff check`, `ruff format --check` | clean | clean |

There is no build step, type checker or JS linter, and no TypeScript. I also compared old and new code directly:

- 3,215 simulated page states and clicks: same page, state and requests, except the wording of one existing crash
  and one scenario where the old code also differs from itself between runs.
- 15 Chromium screenshots of the running app: pixel-identical.
- 30,000 random Apple responses and 1,755 database queries: identical results.

Not checked: live Apple Music requests, the Docker image, Safari and Firefox.

---

## Left alone on purpose

- **MusicBrainz lookup on the album page** (`_mb_query` in `api_releases.py`) looks like a copy of `musicbrainz.py`, but
  AUDIT.md records that it must not retry.
- **`_amp_api_get` and `catalog_get_raw`** share a few lines but treat errors in opposite ways.
- **New Releases and All Albums** stay separate pages: they remember different state and have different empty texts.
- **The two "Discover Similar" sections** (albums, artists) look alike but show different layouts.
- **`main.py`, `insomnia_amp_api.json` and `scripts/`** are manual tools, documented or recently used.

## Survey made before editing, ranked by complexity removed against risk

| # | Opportunity | Outcome |
|---|---|---|
| 1 | Album and artist records built by hand in three places | done |
| 2 | Filter and sort button rows written out 9 times | done |
| 3 | `openModal` is one very long function | done |
| 4 | `client.py` parses artwork, artists and releases separately in each method | done, after adding tests |
| 5 | `/new` page parsing written twice, one copy nested 7 levels deep | done, after adding tests |
| 6 | `list_albums` and `search_albums` are the same query | done |
| 7 | A–Z index, inline text editor and artist avatar written out 2–4 times | done |
| 8 | Numeric settings keep their default in two places each | done |
| 9 | Dead code and one unused dev dependency | done |
| 10 | Config fallbacks that can never apply | done |
| 11 | Storefront config loaded by five separate guards | proposal 3: it changes behaviour |
