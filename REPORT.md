# Pro upgrade — report

Branch: `pro-upgrade` (from `main`). One commit per part.

> Summary is written at the end (Final step). Until then, each part below is
> complete on its own, so work can resume from here.

## How to run and test (all parts)

- Run: `venv\Scripts\python.exe ui\app.py` then open http://localhost:5000
- Tests: `venv\Scripts\python -m pytest -q`
- Lint: `venv\Scripts\python -m ruff check --select E9,F ui engine models services tests`
  (ruff was installed into the venv for this work; it is not in requirements.txt
  because production does not need it.)
- Screenshots: `screenshots/<part>/<screen>_<width>x<height>.png`, taken with
  headless Microsoft Edge driven over the DevTools protocol (no Node.js on this
  machine, so no Playwright). Each shot also records horizontal/vertical page
  scroll, table cards cut off by the felt, hand cards off screen and console
  errors; all were 0 / none unless a part says otherwise.

## Part 0 — Baseline

- All earlier uncommitted work on `main` (2v2 page, side panels, picture cards,
  turn clock, capture picker…) was committed as the first commit of the branch,
  so every later commit only holds that part's changes.
- Lint baseline: 13 pyflakes findings (unused imports/variables) — removed.
  Nothing used them.

## Part 1 — Quick fixes ✅

**What changed**
- Turn clock (online 1v1): 30 s → **12 s** (`TURN_SECONDS`, still overridable by
  the env var). The server owns the deadline (stored in the room blob) and acts
  when it passes; clients only display it. Grace period 3 s → 2 s (covers the
  deal/capture animation before the clock is visible).
- On timeout the server plays the player's **lowest-value card**
  (`timeout_move()` in `ui/app.py`). Capturing stays mandatory, so if that card
  can capture, it captures (most cards if there are several options).
  Previously it used the medium bot.
- Countdown turns **red and pulses in the last 3 seconds**, for both players
  (before: dark red at 8 s, own turn only).
- "Last moves" panel: only the **2 most recent moves, newest first**. It is
  also filled again after a page refresh (from the last action of each side),
  where before it started empty.

**Files**: `ui/app.py`, `ui/sockets.py`, `ui/templates/play.html`,
`ui/static/js/side-panels.js`, `ui/static/style.css`, `tests/test_web.py`.

**Decisions**
- The clock exists only in online 1v1, as before. Games against bots (solo,
  bot rooms, 2v2) have no clock: nobody waits on the human there.
- Tie between several captures of the lowest card: take the most cards. Rules
  are unchanged (the move is always one of the legal moves).

**Verified**: 3 new tests (lowest card played on timeout, capture still made,
12 s total) + all 63 tests pass; lint clean; screenshots of online 1v1 (two
browsers), solo and a bot room at 3 sizes, no scroll or cut-off cards.

**Not verified**: the red state was checked in code and CSS, not caught on a
screenshot (it lasts 3 s).

**How to test**: open an online room in two browsers, do nothing for 12 s:
the countdown goes red at 3 s, then your lowest card is played for you.
