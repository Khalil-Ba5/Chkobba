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

## Part 2 — Cards, table, animation consistency ✅

**What changed**
- **One animation module** (`ui/static/js/chkobba-anim.js`, `window.ChkAnim`)
  now owns deal, play, capture, collect-to-pile and the Chkobba timing for all
  modes. Moved into it: the opening deal (`animateOpeningDeal`, was copied in
  solo and online pages), the deal loop (`dealItems`, was a separate copy in
  2v2), the Chkobba duration (`CHKOBBA_MS`). Removed dead duplicates
  (old particle / "CHKOBBA" text / tak-sound code in `index.html` and
  `play.html`). Durations and easing are the module's constants everywhere.
- **Played card partly hidden — root cause**: the table (`.felt`) has
  `overflow:hidden` *and* a 3D transform. The new table card was animated
  inside it, so during its flight it was clipped by the felt edge and painted
  under the hand / side seats. **Fix**: the flight is done by a copy of the card
  attached to `<body>` (`z-index:999`, `pointer-events:none`); the real card is
  shown at its final place when the copy lands (`_flyIn`). A probe that samples
  every frame during plays (all modes, 3 sizes) found clipped/covered played
  cards before the fix and none after.
- **Table fits the viewport**: `ChkAnim.fitTable()` measures the real cards and
  shrinks them (×0.96 steps, min 34 px) until every card is inside the felt and
  clear of the deck; re-run on resize. Tested with 10 and 12 cards on the table
  in solo, 2v2 and bot rooms at the 3 sizes: no overlap, no deck collision, no
  cut-off, no scrollbar.
- **Cards**: one fixed ratio everywhere (`--card-h: calc(var(--card-w)*1.42)`,
  replacing 16 hard-coded heights). Clear states: hover lift (mouse only),
  selected, and disabled (dimmed) for hand cards that can't be played now. The
  hover gap under a lifted card is still clickable, so the click area follows
  the visible card. Less random rotation on table cards (±2.5°).
- **Sharpness**: pips/ranks are text, backs are SVG, court pictures are
  400×568 images (3×+ their largest display size), so no blur at any size.

**Files**: `ui/static/js/chkobba-anim.js`, `ui/static/style.css`,
`ui/templates/index.html`, `ui/templates/play.html`, `ui/templates/team.html`.

**Decisions**
- The per-page *game flow* code (what happens after a server update, in which
  order) stays in each page; it only calls the shared animation functions.
  Merging the flows would mean rewriting three working state machines for no
  visible gain.

**Verified**: 63 tests, lint clean; screenshots in `screenshots/part2`
(online with two browsers, solo mid-round, 2v2, bot room × 3 sizes): scroll 0,
cut-off 0, hand off-screen 0, no console errors; full-table and per-frame
overlap probes as above.

**Not verified / known**: in 2v2 the "Last moves" list starts empty after a
page reload (the 2v2 state has no last-move field); unchanged from before.

**How to test**: play a card in any mode at a small window size: it flies
above everything and lands fully visible. Resize the window during a round:
the table cards shrink/grow and never overflow the table.

## Part 3 — Chkobba and 7aya moments ✅

**What changed**
- **Chkobba** (~1.2 s, shared `chkobbaAnimation` in `chkobba-anim.js`, used by
  solo, bot rooms, online and 2v2): big gold "CHKOBBA!" banner that pops
  (scale 0.35 → 1.16 → 1) with a glow halo, the table glows and shakes lightly
  (340 ms, added on top of its 3D tilt), gold particles, the `chkobba` sting and
  then the voice line. After 380 ms the swept cards fly to the pile while the
  banner is still up; the banner fades out at 1.2 s. Before: 800 ms of text
  *then* the cards, so the moment is now shorter and reads as one sequence.
- **7aya** (7 of dinari captured, by anyone, in any mode): inside the normal
  capture flight the 7♦ lifts and grows, turns over once (its back shows
  mid-turn, then the face), a gold shine sweeps across it, "7aya!" appears
  above it, with its own sting (`haya`) and voice line (`haya_voice`). It runs
  within the capture's own time, so it adds no wait.
- **Audio manager** `ui/static/js/audio.js` (`window.ChkAudio`), the only path
  for game sounds: preloads every effect, reuses at most 3 players per sound,
  drops a repeat of the same sound within its gap (60–800 ms) and cuts a voice
  line when a new one starts. Volume and mute are saved per player in
  `localStorage` under `chk_audio:<guest id>` (the old shared `chk_sound`
  on/off is read once as the starting value and still written for old pages).
  Mute buttons: home (existing button + slider, now the player's volume), 2v2
  (existing), and a new one in the online/bot-room top bar. Any element with
  `data-audio-toggle` works as a mute button.
- **Sounds** in `ui/static/assets/sounds/`: `card_play.mp3`, `capture.mp3`,
  `deal.mp3`, `deal_start.mp3`, `tap.mp3` (the existing recordings, renamed),
  and new placeholders `chkobba.mp3`, `chkobba_voice.mp3`, `haya.mp3`,
  `haya_voice.mp3`. The voice placeholders are Windows text-to-speech; the
  stings are synthesised. `tools/make_placeholder_sounds.py` rebuilds them.
  Swap in real recordings by keeping the file names.
- Per-page copies of the sound helpers (solo, online) were removed; old
  `_chkAudio(kind)` calls still work through a small shim.

**Files**: `ui/static/js/audio.js` (new), `ui/static/js/chkobba-anim.js`,
`ui/static/style.css`, `ui/templates/partials/sound_urls.html`,
`ui/templates/partials/hud_play.html`, `ui/templates/partials/hud_index.html`,
`ui/templates/index.html`, `ui/templates/play.html`, `ui/templates/team.html`,
`ui/static/assets/sounds/*` (new), `tools/make_placeholder_sounds.py` (new);
removed `ui/static/sounds/cards/*`, `ui/static/sounds/tak.wav`,
`ui/static/sounds/generate.py` (moved/replaced). Background ambience files are
unchanged.

**Decisions**
- `/assets/sounds` lives under Flask's static folder
  (`ui/static/assets/sounds`, served at `/static/assets/sounds/…`) instead of a
  new route: same caching and versioned URLs as every other asset.
- "Per user" = per player identity the app already has (guest id), stored in
  the browser. No DB column: it is a device preference and needs no migration.
- 7aya plays for both sides' captures (it is a key point either way).
- Input: the Chkobba wait before the sweep went from 800 ms to 380 ms; the
  whole Chkobba capture (wait + flight) is ~1.4 s, under the 1.5 s limit. The
  7aya effect adds 0 ms. Effects are client-only and never touch game state or
  socket events, so online games cannot desync because of them.
- `prefers-reduced-motion`: no scale/shake/particles/flip; the banner and
  "7aya!" label show still, sounds play, and the sweep starts after 120 ms.

**Verified** (headless Edge, `Audio.play` hooked to log what plays):
- Order and timing: `chkobba` 0 ms, `chkobba_voice` 126 ms, sweep starts
  381 ms, `haya` 565 ms, `haya_voice` 682 ms, `capture` ~1.3 s. All effect
  elements are removed afterwards (0 left in the DOM).
- Same sound requested twice at once → played once.
- Volume 0.5 + mute saved under `chk_audio:<guest id>` and still set after a
  reload; muted → nothing plays.
- Reduced motion: sweep after 126 ms, sounds still play, no console errors.
- Frame captures: `screenshots/part3/chkobba_*` and `haya_*` (effect frozen
  mid-way) at 3 sizes; game screens (online, solo, 2v2, bot) at 3 sizes with no
  scroll/cut-off and no console errors. 63 tests pass, lint clean.

**Not verified**: actual audio output (headless runs muted; playback calls and
volumes were checked instead); haptics (no device).

**How to test**: in solo, capture all table cards → banner, shake, sting and
voice, cards sweep to your pile. Capture the 7♦ → it lifts, turns, shines,
"7aya!". Toggle the speaker button, reload: the setting stays. Turn on
"reduce motion" in the OS: same moments without movement.

## Part 4 — Professional visual design ✅

**What changed**
- **Design tokens** in one file, `ui/static/css/tokens.css`, loaded first on
  every page: colours (surfaces, felt, card, brand, text, states, as hex and
  as `r,g,b` for alpha), fonts and a type scale, a 4 px spacing scale, radii,
  shadows, motion, layout sizes and z-index layers. The old variable names in
  `style.css` (`--gold`, `--bg`, `--text`, …) now point at tokens, so older
  rules follow them.
- **Hard-coded values replaced** in `style.css` by a scripted pass, about 380
  in all: every gold/cream `rgba()`, the brand/text/background hex colours,
  font families and single-value radii. Brown panels became the green "ink"
  surface. About 92 hex values remain on purpose: card artwork details,
  gradient stops and one-off state colours that are not part of the palette.
- **Look**: deep green-black surfaces with gold accents around the existing
  green felt and wood table; Cinzel for display, Inter for UI. The Tunisian
  touch is a new, original eight-point-star (zellige-style) tile
  (`ui/static/img/pattern-zellige.svg`), used very faintly: a band under the
  top bar, behind the home hero, and in a corner of each mode card.
- **Top bar** on every page (home, solo, online, bot room, 2v2, lobby,
  history): logo mark + wordmark on the left; on the right the sound button,
  then the player's avatar, name, **level and W/L** and the menu. Fixed 56 px
  height, 40 px touch targets. On phones the wordmark and the name/stats text
  hide, leaving the logo, the buttons and the avatar. 2v2 now has the same
  brand and player menu.
- **Home page**: one gold **Play now** button (starts a game against the
  computer straight away, first to 11), "Resume" when a game is saved, a live
  **players-online** count (refreshed every 30 s), four **mode cards** (Online
  1v1 with quick match and a lobby link, Play a friend, Vs computer with the
  full setup panel, 2 vs 2), a **stats summary** (level and progress bar,
  games, win rate, streak, best streak) and the **5 most recent games**
  (result, opponent, mode, score, date).
- **Accessibility (WCAG AA)**: faint text colours (`rgba(…, .35–.6)`, 43
  rules) moved to the muted/subtle text tokens; avatar colours darkened so
  white initials are ≥ 5:1; result badges and the empty-table hint fixed.

**Files**: `ui/static/css/tokens.css` (new), `ui/static/img/pattern-zellige.svg`
(new), `ui/static/style.css`, `ui/templates/index.html`,
`ui/templates/team.html`, `ui/templates/history.html`, `ui/templates/lobby.html`,
`ui/templates/play.html`, `ui/templates/partials/hud_brand.html`,
`ui/templates/partials/hud_user_menu.html`, `ui/app.py` (template helpers
`me_stats()`, `players_online()`, route `/api/online`), `ui/sockets.py`
(presence), `services/stats.py` (new), `services/presence.py` (new),
`services/names.py` (avatar palette).

**Decisions**
- **Play now = an instant game against the computer.** It always starts at
  once; online quick match can wait for an opponent, so it is a mode card.
- **Level**: 10 XP per game + 20 per win; level n starts at 25·(n−1)² XP.
  It is a display of experience only; it does not affect play.
- Stats in this part are computed from the existing match table; Part 5 moves
  them to their own table with a migration (the template helper stays).
- "Players online" counts distinct players with an open socket in this server
  process (with several workers it would count per worker).
- The wood around the table stays: it is the existing table art; the new
  palette is applied to everything around it.

**Verified**
- Contrast audit in the browser on every screen at 3 sizes (each visible text
  element against its real background, incl. the wood/felt): **0 failures**
  (51–60 text elements per desktop screen). Before the fixes: 5 failures.
- Screenshots `screenshots/part4/` (home with 6 seeded games, solo, 2v2, bot
  room, online, lobby, history × 3 sizes): game screens have no scroll or
  cut-off; home scrolls vertically by design; no console errors.
- 63 tests pass, lint clean.

**Not verified**: the AA audit approximates the wood texture by its average
colour; text over the photo itself (only the side labels) was checked by eye.

**How to test**: open `/`: Play now starts a game; the mode cards open quick
match, the invite dialog, the bot setup and 2v2. Play a game to the end: the
top bar's level/W–L and the home stats and recent games update.
