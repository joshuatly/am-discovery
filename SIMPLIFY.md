# Simplification report

Branch `claude/simplify-repo`, from `bdefa64`. Work in progress.

## Checks at the start

| Check | Result |
|---|---|
| Python tests | 806 passed |
| Frontend tests | 542 passed |
| `ruff check`, `ruff format --check` | clean |

There is no build step, type checker or JS linter, and no TypeScript in the repo.

## Survey, ranked by complexity removed against risk

| # | Opportunity | Risk |
|---|---|---|
| 1 | The album and artist records are built by hand in three places (AUDIT.md suggests merging them) | low |
| 2 | Region / status / type / sort button rows are written out 10 times on 4 list pages | low |
| 3 | `openModal` is one 560-line function | medium |
| 4 | `client.py` parses artwork, artists and releases separately in each method | low, after adding tests |
| 5 | `/new` page parsing is written twice, one copy nested 7 levels deep | low, after adding tests |
| 6 | `list_albums` and `search_albums` are the same query twice | low |
| 7 | A–Z index, inline text editor and artist avatar are each written out 2–4 times | low |
| 8 | Numeric settings keep their default in two places each, 7 times over | low |
| 9 | Dead code: methods, columns, options and one dev dependency nothing uses | low |
| 10 | Config fallbacks that can never apply, some contradicting the real default | low |
| 11 | The storefront config is loaded by five separate guards (the "recurring bug" in CLAUDE.md) | changes behaviour: proposal |
