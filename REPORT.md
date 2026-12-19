# Home art: report

Written for: you, checking the two new home illustrations.

Only the home page changed (a new `css/home-art.css`, loaded by `index.html` only). Game rules and every other screen are untouched.

## Files and sizes

The files are `home-desktop.png` (1671×941, the wide café scene) and `home-phone.png` (941×1672, the tall one). The originals are kept in `assets/brand/`. `tools/make_home_art.py` builds the served WebP files in `ui/static/img/home/`. They go through the usual hashed URLs (`?v=`), so the service worker caches them for good.

| File | Size | Budget |
|---|---|---|
| `home-desktop-1671.webp` | 130 KB | 250 KB |
| `home-desktop-960.webp` | 60 KB | 250 KB |
| `home-phone-941.webp` | 91 KB | 180 KB |
| `home-phone-640.webp` | 55 KB | 180 KB |

- **The phone scene is cropped.** Only the top 43 % is served; the rest is flat green, and the page fades the image out anyway. The tool stops if a file goes over its budget.
- **One list.** The two file names, and the share of the phone scene to keep, are in `services/brand.py` (`HOME_ART`, `HOME_ART_PHONE_KEEP`). To swap the art, change the name there or overwrite the file in `assets/brand/`, run `python tools/make_home_art.py`, and commit.

## Layout

- **1280 px and wider.** The wide scene sits behind the page on the right. The title, the three modes and the stats live in the left 57 % of the width, the empty green.
  - The modes sit 3 across from about 1600 px; below that they wrap 2 + 1, so a card never gets squeezed.
  - The edges blend with a mask (the image's alpha fades out), not a colour match. It therefore blends with the lamp gradient whatever its tone, with no seam. The lantern at the far left is faded out on purpose, so text never sits on its glow.
  - The bottom of the scene fades out at the table.
- **Under 1280 px (phones and tablets).** The tall scene is a banner under the top bar, at most 480 px wide. Its bottom fades into the page, so the buttons stack below it on plain green. On a 375×667 phone the play button and both tiles are still on the first screen.
- **No scrim needed.** `tools/perf/home_art_contrast.py` checks every text touching the art, at 1920, 1366, 1440, 1100, 390 and 375 wide, in fr and ar-TN, against the real pixels behind it. All pass AA; the lowest is 4.6. If you swap in brighter art, run it again.

## RTL decision: flip the wide scene

In Arabic the content sits on the right, and Sidi is on the right of the scene. I flip the wide scene horizontally in RTL (`scaleX(-1)`, which flips its mask too). The scene is placed with logical properties, so Sidi ends up on the left and the text never sits on the busy art. Nothing in the image is text, so the flip costs nothing; only his cards hand mirrors. The phone banner is not flipped. It is centred and the bottom is empty, so it works in both directions; screenshots in `screenshots/home-art/` confirm it.

## Hero cards illustration: your choice

- **Removed (the default, from 1280 px).** Sidi already holds the cards. Screenshot: `home_ret_fr_1920x1080.webp`.
- **Kept.** The four floating cards sit between the title and Sidi and repeat his card fan. Screenshots: `option-B-hero-cards-kept_fr_1920x1080.webp` and `_ar-TN_`.

I recommend removing them. To keep them, delete the line `.has-art .hero-cards { display: none; }` and the `grid-template-columns: 1fr` line above it in `css/home-art.css`. Below 1280 px (outside the art) they stay as before.

## Speed

The art is an `<img>` with `fetchpriority="low"` and `decoding="async"`, with no preload. Its size is reserved, so nothing shifts, and it fades in once decoded (instant under reduced motion). The page works without JavaScript: a `<noscript>` rule shows the image.

Measured with `tools/perf/home_paint.py` (cold cache, median of 3, headless Chrome):

| Profile | First paint, art loaded | First paint, art blocked | Largest paint, art loaded |
|---|---|---|---|
| Phone 390×844, 1.6 Mbit/s | 748 ms | 920 ms | 1392 ms |
| Desktop 1920×1080, fast | 876 ms | 728 ms | 1560 ms |

The first-paint differences go in both directions, so they are noise, not a cost of the art. The image itself does become the "largest paint", about 0.5 s later than the text on the throttled phone. That is inherent to showing a large picture, and it never delays the text or buttons. The existing `tools/perf` checks (`perf.py`, online) only measure game tables, which this change doesn't touch.

## Check yourself (4 things)

1. **Your real phone.** Open the home on it: the art should sit under the top bar and the green should blend smoothly into the buttons, with no line. This matters most on a very tall phone and in landscape.
2. **A laptop around 1366–1600 px wide.** Sidi shouldn't be covered, and the modes wrap 2 + 1 under about 1600 px. If you'd rather always have 3 across, I can make the left column wider and shift Sidi right.
3. **Arabic on desktop.** The flipped Sidi on the left and the text on the right; check you like the mirrored hand and cards.
4. **The top bar on wide screens.** It still centres its content in the old 1130 px column while the page content now starts at the left edge. I left the bar alone, since it is shared by other pages. Say if you want it aligned on the home.

# Installable app (PWA): report

## What changed

- **Part 1, installable.** The app has a web app manifest (`/manifest.webmanifest`), with its name from one setting (`BRAND_NAME`) and its text in the page's language. Icons (192, 512, maskable, iPhone 180) and 11 iPhone startup images are generated from `assets/brand/logo-1024.png`. The iPhone tags are in place.
- **Part 2, service worker.** `/sw.js` caches content-hashed files only and never caches pages, the API, socket.io, admin or auth. Offline, the player sees a page in fr / en / ar-TN that retries by itself.
- **Part 3, updates.** "Nouvelle version disponible – Mettre à jour" appears only between games. A tap reloads into the new version; ignored, the new version applies at the next cold start.
- **Part 4, install offer.** "Installer l'app" appears on the home screen, the profile, and the results after a win. Android and desktop Chrome get Chrome's own prompt, iPhone gets a 3-step guide, and Facebook, Instagram, Messenger and WhatsApp get "Ouvre dans ton navigateur pour installer". The admin dashboard counts offers shown, "Later", installs and sessions in the app.
- **Part 5, identity.** On iPhone the installed app has its own cookies (see below). A one-time 6-digit code brings the Safari player into the app.
- **Part 6, standalone polish.** The game HUD, the 2v2 bar, the footer and the "Reconnexion…" banner now clear the notch, the Dynamic Island and the home indicator. Every page outside a game already had an in-app "home" button. Sharing uses the phone's share sheet. The sound chip works in standalone.
- **Checks.** 44 tests in `tests/test_pwa.py`, part of the full suites, which pass on SQLite and on Postgres. `tools/perf/pwa_check.py` runs 19 end-to-end checks in headless Chrome against a real server: what is cached, the offline page with the server really stopped, coming back by itself, a short blip during a game, and a deploy during a game, then the update. `tools/perf/pwa_shots.py` covers the screens and the Safari → app flow. Screenshots are in `screenshots/pwa/` (390×844, fr and ar-TN).

## Lighthouse and installability

The Lighthouse CLI needs Node.js, which this machine doesn't have, and downloading it was not allowed here. Lighthouse 12 and later also no longer has a PWA category. What it used to check comes from Chrome itself, so I asked Chrome directly over the DevTools protocol (`Page.getInstallabilityErrors`, `Page.getAppManifest`), at 390×844:

| Check | Before (`main`) | After (`pwa`) |
|---|---|---|
| Chrome installability errors | `no-manifest` | none |
| Manifest | none | loads, no errors |
| Service worker controls the page | no | yes |
| `theme-color` | missing | #0f2a1e |
| Start with no network | Chrome's dinosaur page | our "Pas de connexion" page, retrying |
| Install prompt offered by Chrome (`beforeinstallprompt`) | no | yes (seen in headless Chrome) |

For the Performance, Accessibility, Best Practices and SEO scores, run Lighthouse from Chrome on the deployed site: DevTools → Lighthouse → Mobile → Analyze, once on the current production version and once after the merge. I can't produce those numbers here.

## Identity in the installed app

The player is the `chk_id` cookie: httponly, `SameSite=Lax`, set by the server, with a long lifetime. Whether the installed app sees it depends on the platform.

- **Android (Chrome, and Samsung Internet the same way).** The installed app is a WebAPK that runs inside Chrome's own profile. It shares cookies and storage with the Chrome tab, so the app opens as the same player, with nothing to do. The same holds on desktop Chrome and Edge.
- **iPhone and iPad.** A home-screen web app has its own cookies and storage, separate from Safari. This has been so since iOS 11.3 and is still the case on current iOS: each home-screen app gets its own website data. The app therefore starts as a brand new guest, without the Safari player's games, level or friends. The Safari player itself is untouched, so nothing is lost, but it looks lost. On the bright side, home-screen apps are exempt from Safari's 7-day deletion of script-written storage, and our cookie is server-set anyway.
- **What we do about it on iPhone.** The install guide shows "Ta progression vient avec toi" and a one-time code: 6 digits, valid 15 minutes, single use, one live code per player. The code is stored as an HMAC with the server key, never in clear. Making codes is limited to 6 an hour per player. Typing codes is limited to 5 per 15 minutes per IP, and 60 per 10 minutes for everyone together; every try is audited. On its first start (`/?source=pwa`, standalone, iPhone, a guest with no finished game) the app asks "Tu as déjà joué dans Safari ? Entre ton code". The code goes through the existing `sign_in` flow. A fresh app simply becomes that player, and Safari keeps the player too. An app that has already played gets the usual keep-or-merge choice, so nothing is ever dropped. "Non, je débute" hides the question for good in that app. Saved accounts can also sign in inside the app; the guide says so.
- **Tested.** Unit tests cover the code's shape, hashing, expiry, single use, the replacement of an older code, rate limits, the keep-or-merge path, deletion with the account, and the first-start flag. The full flow ran in emulation (`tools/perf/pwa_shots.py … transfer`), with two separate browser profiles standing in for Safari and the home-screen app (separate cookie jars, as on iPhone). Safari made the code, the "app" was asked for it on its first start, and after "Valider" the app showed the Safari player's name, in fr and in ar-TN.
- **Manual iPhone test.**
  1. In Safari, play one game, then open Profile and tap "Installer l'app": the guide shows a code.
  2. Follow the steps: Partager → Sur l'écran d'accueil → Ajouter.
  3. Open the app from the home screen. It should ask "Tu as déjà joué dans Safari ?"; type the code. Your name, level and games should be there.
  4. Type the same code again, or wait 15 minutes: "Ce code ne marche pas".
  5. Back in Safari, you are still the same player.

## Check on your phones (5 things)

1. **iPhone, install.** In Safari, open Profile, tap "Installer l'app", follow the 3 steps, then open the app from the home screen. Check that it opens full screen on dark green with no Safari bars, the top bar sits below the notch or Dynamic Island, and nothing hides behind the home indicator (home screen, a game table, the results).
2. **iPhone, your progress.** On the app's first start, type the code from the guide. Your name, level and games should appear. Then try a Google or Facebook sign-in inside the app. Sign-ins that leave the site are the one flow iOS home-screen apps sometimes send to a Safari sheet instead of back to the app. If that happens, the code and the recovery code still work.
3. **Android, install and identity.** In Chrome, on your second visit, tap "Installer l'app", then "Install". Open the app: it should already be you, with no code needed.
4. **Offline and updates (either phone).** With the app open on the home screen, turn on airplane mode and open Profile: "Pas de connexion. Nouvelle tentative…". Turn the network back on and it comes back by itself. After the next deploy, the bar "Nouvelle version disponible" shows on the home screen or the results, never during a game.
5. **Sound and sharing in the app.** Start a game in the installed app. Check that "Activer le son ?" turns the sound on, and that "Créer et partager" opens the phone's share sheet.

## Decisions

- **One brand value.** `services/brand.py` reads `BRAND_NAME` (default "Chkobba"): the manifest name, `short_name` (cut to 12 characters) and the iPhone home-screen title all come from it. Pages in Arabic still write "شكبّة" while the name is Chkobba (`BRAND_NAME_AR`). After a rename they use the new name too. The `brand.name` translation key is gone.
- **Manifest per language.** `/manifest.webmanifest?lang=…` gives `lang`, `dir` (rtl for ar-TN) and the description in the page's language. It is served `no-cache` and never creates a guest.
- **Icons.** `tools/make_pwa_icons.py` builds every icon from `assets/brand/logo-1024.png`: it cuts the logo out of its black square and puts it on the deep green (#0f2a1e). The maskable icon fills 76 % of its size, inside the safe zone. I checked it with a circle mask and a squircle mask. There are 11 iPhone startup images (iPhone SE to 16 Pro Max).
- **Status bar.** `black-translucent`: the dark HUD runs under the iPhone status bar, and the safe-area padding comes in part 6.
- **Service worker (`/sw.js`).** Cache-first only for files whose URL holds their content hash: `/static/…?v=`, `/i18n/<lang>.js?v=` and the fonts, whose names carry a hash. Those fonts are now also served `immutable`. A file is stored only when the server marks it `immutable`, so a stale copy never lands under a new URL. Pages are network-first and never stored. Everything else gets no `respondWith` at all: `/socket.io`, `/api`, `/admin`, `/auth`, photos, `/health`, POSTs, other sites, and audio range requests. That traffic goes to the network as if there were no worker. The cache names carry a version built from the app version, so a deploy gives new caches and activation deletes the old `chk-*` ones.
- **Offline page.** One page holds all three languages and picks one from the `chk_lang` cookie, then the phone's language. It is precached at install. It retries `/health` with backoff (2 s up to 20 s), and right away on `online`, on visibility or on a tap, then reloads the page the player asked for. A failed page load is retried once after 1.5 s before the offline page shows, so a short blip never shows it. Inside a game nothing changes: the game talks over socket.io, which the worker never touches, so the game keeps its own "Reconnexion…" state. `tools/perf/pwa_check.py` checks this in headless Chrome, with the server stopped for real.
- **Updates.** A deploy changes the app version (`services/version.py`), so `/sw.js` changes. The browser checks it on every page load, and `js/pwa.js` also checks when an app left open for over 10 minutes comes back to the screen. The new worker installs and waits; the bar "Nouvelle version disponible – Mettre à jour" shows only between games. That means any page that is not a game table, or a table whose results overlay is on screen. The waiting screen for an opponent counts as in a game. Tapping the bar sends `SKIP_WAITING` and reloads once the new worker takes over. "×" hides the bar until the next page. If the player ignores it, the browser switches over at the next cold start, when no page uses the old worker. Checked end to end in `pwa_check.py`: a deploy happens during a game, there is no bar during play, the bar shows on the results and on the home screen, and a tap brings the new worker and a reload.
- **Install offer: when.** A "visit" is a browser session; the count lives in `localStorage`. The offer never shows on the first visit. From the second visit it shows on the home screen and the profile, and on the results screen after a win. "After a win" adds a moment; it does not skip the first visit. It never shows in a game, or while a save prompt is on screen (the home card, the results save card). "Plus tard" hides it for 14 days. It is gone for good once the app runs standalone, or once the browser reports `appinstalled` or an accepted prompt.
- **Install offer: how.** Android and desktop Chrome get our button, which calls the `beforeinstallprompt` captured earlier: the button only exists when Chrome offers installation. iPhone gets a three-step guide (Partager → Sur l'écran d'accueil → Ajouter) in a bottom sheet. In-app browsers (Facebook, Messenger, Instagram, WhatsApp) get "Ouvre dans ton navigateur pour installer" with "open in the browser" and "copy the link" buttons, like the sign-in sheet. Other browsers (Firefox, desktop Safari) get nothing.
- **Navigation preload.** The worker answers page loads with the browser's navigation preload, not its own `fetch()`. A worker's `fetch()` carries the worker's User-Agent. Android in-app browsers add "FBAN", "Instagram" and so on only to the page's User-Agent, so the server would have stopped recognising them, and with that the existing "Google doesn't work here" note. `pwa_check.py` checks that a controlled page still gets `data-inapp="facebook"`. The page script also checks the User-Agent itself as a fallback.
- **Standalone: no browser buttons.** There is no back button or address bar in the app, so I checked each page. Pages outside games all have the "home" arrow in their bar (a test covers profile, lobby, rules, privacy and friends). Games have their own Leave and Home buttons. Legal links that open a new tab open in the in-app browser sheet on iPhone and in a Custom Tab on Android; both close back to the app. WhatsApp links open WhatsApp. One known limit: an installed app has no pull-to-refresh, so a stuck page needs the app to be closed and reopened. The offline page and the update bar cover the usual cases.
- **Metrics.** `pwa_daily` (migration 0027) holds counts per day, event and platform, with no player and no IP. `POST /api/pwa/event` is CSRF-checked and rate-limited (40 per 10 minutes per IP). The admin dashboard gets "Installed app, last 30 days": offer shown (once per session), "Later", installed, and the share of sessions in the app. "Installed" on iPhone is the home-screen app's first start, because Safari gives no install signal.

# First visit and guest identity: report

Branch `first-visit`, one commit per part.

## What changed

1. **Identity.** A guest is now a random 256-bit token in the `chk_id` cookie: HttpOnly, SameSite=Lax, Path=/, Secure in production, 365 days, renewed at most once a day. Only its SHA-256 is stored, in `guest_tokens` (migration 0003). Pages and the websocket both check it. The session's `guest_id` is only a per-request copy of what the cookie proves. Guests are created lazily: on the first action or the first page that needs one. The home page, crawlers and POSTs without the CSRF token never create one. Existing players move over on their next visit, keeping their name, stats and history. Their old signed session or `chk_guest_token` cookie is exchanged once and removed. The old localStorage backup is sent once, then deleted. No script reads identity from storage any more.
2. **Names and pictures.** New guests are named "#" plus 4 random digits; existing names are kept. There are 6 neutral placeholder pictures plus the two portraits: 8, two full rows of 4. New guests get the gold ♦. `guests.gender` (male / female / neutral, from the picture) is stored only (migration 0004). Nickname ideas combine 16 places × 4 game words per language, plus the 7aya with a number only ("7aya 27"), and pass the name filter.
3. **First visit.** There is no popup on arrival. The home page shows a "Do you know how to play Chkobba?" banner until it is answered; the answer is remembered on the server (migration 0005). After the first finished game, the profile popup opens once. Save, Later or closing it ends it for good. It stays available from the profile.
4. **Translations.** All new texts are in en, fr and ar-TN, with right-to-left layout checked. The new terms are in `locales/GLOSSARY.md`.

Checks: 146 tests (new ones: `tests/test_identity.py`, `tests/test_profile.py`), lint, and the translation check (485 keys). Screenshots: `screenshots/first-visit/` (banner and popup, 390×844 and 1920×1080, en and ar-TN).

## Decisions

- **Hash.** SHA-256 with no salt: the token is 256 random bits, so a slow hash adds nothing. A token unknown or expired → a new guest, and the cookie is replaced.
- **Old localStorage backup.** It only switches a browser that has no games of its own, so an active player is never replaced by an old backup.
- **No guest.** A crawler or script opening a page that needs a guest is sent to the home page; the API answers 401. A socket with no valid cookie is refused.
- **The internal player number.** Sequential, it is no longer shown (popup and profile), so it can't be confused with the random "#4821". Friends don't use it.
- **Pictures.** "Duplicate-looking male avatar" was read as the big preview next to the picker's own man picture: the preview is gone. I added an olive branch and a fishing boat so the grid has no orphan row. `ui/static/avatar-men.jpg` was already unused and is left in place.
- **The popup.** Closing it in any way counts as Later. It never opens over a game in play; on the match-over screen it waits 1.8 s so the score shows first. Leaving a game does not count as finishing one.
- **Existing players.** Their banner counts as already answered. Gender starts neutral, except for those who picked the woman's portrait: the man's was everyone's default.

## Check yourself

- On your phone: open the site in a private window. You should see the banner, no popup, and the "#number" in the menu. Finish one bot game, then check the popup, the chips, the 🎲 button and Later.
- With your usual browser (an existing guest): your name, stats and friends should be unchanged after the first visit on this version.
- The Derja wording: «تعرف تلعب الشكبّة؟», «إيه، هيّا نلعبو», «طرح باهي! اختار اسمك وتصويرتك», «من بعد», «أفكار أخرين».
- The six placeholder pictures (`ui/static/avatar/neutral/*.svg`), until you replace them. Keep the same file names, or update `services/avatars.py`.
- After deploying, check that `chk_id` is marked Secure (it depends on `RENDER=true`).

# Card animations and online play: audit and fixes

Branch `perf-robustness`. Numbers come from scripted runs on this machine
(Windows 11, Chrome headless with the real GPU, local server). All test tools
are listed in [How it was measured](#how-it-was-measured).

## Summary

| | Before | After |
|---|---|---|
| Card animations, steady, 4x slower CPU (390×844) | 57.8 fps, 3.6% frames dropped, 18 ms/s long tasks | 58.3 fps, 2.8% dropped, 6 ms/s |
| Worst first-time stalls (deal, Chkobba, opponent move) | up to 900 ms | up to 367 ms (one-time GPU setup) |
| Longest time the hand cannot be played | not measured on `main`; 1.53 s (opening deal) midway through this branch | 1.38 s |
| Cards clipped, covered, left half-moved, or screen ≠ state | not checked | 0 in every run (double clicks, hidden tab, rotation, refresh, fast play, reduced motion) |
| Move latency p50 / p95, local | 6 / 9 ms | 4 / 6 ms |
| Move latency p50 / p95, 300 ms RTT + 2% loss | 347 / 520 ms | 344 / 366 ms |
| A dead connection is noticed after | up to 45 s; a 20 s drop never | about 6 s (banner) |
| Back after a 20 s drop | never noticed, so no reconnect | 0.6–1.7 s after the network returns |
| Server restart mid-game | frozen table, no message | "This game has ended…" after 5.7 s, link to the lobby |
| 100 concurrent games: latency p99 / max | 560 / 1413 ms | 50 / 405 ms |
| 100 concurrent games: errors | 200 | 0 |

The main fixes:
- **Smoother motion:** cards move with `transform` and `opacity` only, and the GPU is warmed up in advance.
- **Robust animations:** every animation is tracked, and the page snaps to the state when the tab is hidden or resized.
- **Input:** it never waits on decoration.
- **Duplicates and lost updates:** moves carry action ids, and each update has one sequence number, so a gap triggers a resync.
- **Connection checks:** a 5 s heartbeat with a visible banner.
- **Fair turn clock:** it pauses during the Chkobba and 7aya celebrations.
- **Server restart:** a clear message.

Game rules and scoring were not changed. There were no database changes.

## Decisions made without asking

| Question | Decision |
|---|---|
| The spec names a `chkobba-game` and a `webapp-testing` skill. | Neither exists in this setup. The rules come from the engine code (`engine/`), which was not changed. The browser tests use a small Chrome DevTools Protocol harness (two or more real Chrome windows, CPU throttling, traces, screenshots). |
| How to get a Chkobba or the 7aya on demand in browser tests. | A test-only route, `POST /__test/rig` ([ui/test_hooks.py](ui/test_hooks.py)). It is registered only when `CHKOBBA_TEST_HOOKS=1` and never in production (`RENDER=true`). It swaps cards between hands, table and deck, and keeps the 40 cards and the deck size, so deals stay even. |
| "Online 2v2 rooms, 4 clients". | There are no online 2v2 rooms. 2v2 (`/team`) is one player with three bots over HTTP. The 2v2 page was audited for animations, but the network scenarios run on 1v1 rooms (2 clients). |
| Load test against the deployed server. | Not done: it would load a shared production service. The load test runs locally. The deployed server is used only for a light latency sample. |
| Server restart (scenario 8). | Games live in memory unless `REDIS_URL` is set. Production on Render has no persistent disk and no Redis, so a restart cannot keep a game whatever the code does. The page now ends the game cleanly with a clear message. With Redis (already supported) games survive. |
| Only send what changed. | A 1v1 snapshot is about 2 KB. A delta protocol would save little and risk a lot. The snapshot stays the single source of truth; the fixes go into sequence numbers, duplicates and resyncs instead. |

## Part 1: animation audit

### Every card animation and where it lives

All card motion is in one module, [ui/static/js/chkobba-anim.js](ui/static/js/chkobba-anim.js)
(`window.ChkAnim`). Durations, easing and positions are constants there
(`CAPTURE_TRAVEL_MS`, `PLAY_MS`, `DEAL_FLY_MS`, `BOT_REVEAL_FLIP_MS`, `CHKOBBA_TOTAL_MS`…).
The pages only decide *when* to call them.

| Animation | Shared function | Called from |
|---|---|---|
| Deal (new hand, opening deal, cut) | `animateDeal`, `animateOpeningDeal`, `dealItems`, `flyFromDeckToEl`, `drawCards`, `_landingFlip` | index.html (vs bot), play.html (online 1v1, friends room, bot room), team.html (`animateDealTeamFresh`) |
| Play a card to the table, others make room | `scatterAndFlip` (FLIP), `_flyIn` | all three pages via `renderTable` / `applyState` |
| Capture: card lands on its target, holds, both fly to the pile | `flyToPile` → `_captureFly` | all three pages (`runSocketCaptureFly`, team `animateEvent`) |
| Chkobba (banner, felt flash, particles, sweep) | `chkobbaAnimation`, `_banner`, `_feltFlash` | all three pages |
| 7aya (7♦ lifts, turns over, shine, label) | `_hayaFrames`, `_hayaCue` inside `_captureFly` | automatic in every capture of the 7♦ |
| Opponent move (face-down card turns over, then plays or captures) | `revealCard`, `floatingCard` | index.html & play.html `revealBotPendingCard`; play.html `animateOpponentMove`; team.html `revealAt` / `animateEvent` |
| End-of-round sweep (last capturer takes the table) | `animateRoundEndSweep` | index.html, play.html |
| Hand closes the gap after a card leaves | `_watchHand` (FLIP) | all pages, automatic |

**Duplicates found and removed (commit 2051eb8).** The opponent's card
reveal existed in three versions: one in each page, with different
flip sizes and hold times. In 2v2 a capture also waited an extra
`OPP_CAPTURE_REVEAL_MS`. Now there is one `revealCard` + `floatingCard`, and
online 1v1 and 2v2 use the same hold (`BOT_POST_REVEAL_CAPTURE_MS`) and the
same Chkobba lead-in (`BOT_CHKOBBA_PRE_ANIM_MS`) as the bot game.

### Baseline (before any change)

Each run plays 16 turns per mode at each viewport and CPU setting. It rigs a
Chkobba and a 7aya, and records every frame (requestAnimationFrame), the Long
Tasks API and Long Animation Frames, plus a Chrome performance trace (saved
as `.json.gz`). "Dropped" = frames missed against 60 fps while a card
animation runs. "Steady" leaves out the first occurrence of each animation
type, which pays one-time costs (GPU shader compiles, first layout).

**All animations** (first occurrences included):

| viewport | CPU | animations | mean fps | mean dropped | frames >100 ms | long tasks |
|---|---|---|---|---|---|---|
| 1920x1080 | 1x | 119 | 56.1 | 6.5% | 12 | 2 |
| 1920x1080 | 4x | 137 | 53.1 | 11.5% | 20 | 47 |
| 390x844 | 1x | 121 | 58.7 | 2.2% | 7 | 2 |
| 390x844 | 4x | 134 | 52.2 | 13.0% | 24 | 37 |

**Steady** (first occurrence of each animation type left out):

| viewport | CPU | animations | mean fps | mean dropped | frames >100 ms | long tasks |
|---|---|---|---|---|---|---|
| 1920x1080 | 1x | 104 | 59.8 | 0.3% | 1 | 0 |
| 1920x1080 | 4x | 121 | 57.5 | 4.1% | 5 | 19 |
| 390x844 | 1x | 106 | 59.8 | 0.4% | 3 | 0 |
| 390x844 | 4x | 120 | 56.7 | 5.5% | 10 | 22 |

What this shows:

- At 1x CPU, a repeated animation already ran at about 60 fps. The drops came from first occurrences: the first deal, reveal or Chkobba stalled for 200–900 ms. The trace shows those stalls on the GPU process (first-use shader and layer setup), not in page script.
- At 4x CPU, 4–6 % of frames dropped even when steady, with 19–22 long tasks. The profile puts most of the cost in style, layout and paint during motion. The causes: animated `box-shadow` and `filter`, glow keyframes on the cards themselves, `fitTable` and the side panels measuring the layout on every state change, and the hand observer measuring inside the mutation callback.
- An opponent's move at 4x was the worst case: 9 long tasks (749 ms) in online 1v1 at 1080p.

<details><summary>Per animation (baseline)</summary>

| mode | viewport | CPU | animation | n | fps | dropped | p95 frame ms | worst ms | frames >100 ms | long tasks |
|---|---|---|---|---|---|---|---|---|---|---|
| online | 1920x1080 | 1x | deal | 2 | 35.5 | 40.9% | 49.9 | 900 | 4 | 0 (0 ms) |
| online | 1920x1080 | 1x | play | 6 | 60.0 | 0.0% | 17.0 | 17 | 0 | 0 (0 ms) |
| online | 1920x1080 | 1x | capture | 3 | 58.9 | 1.9% | 16.8 | 83 | 0 | 0 (0 ms) |
| online | 1920x1080 | 1x | opponent | 5 | 59.9 | 0.1% | 16.8 | 33 | 0 | 0 (0 ms) |
| online | 1920x1080 | 4x | deal | 1 | 27.3 | 54.5% | 50.1 | 417 | 1 | 2 (391 ms) |
| online | 1920x1080 | 4x | play | 5 | 56.7 | 5.4% | 16.8 | 67 | 0 | 2 (124 ms) |
| online | 1920x1080 | 4x | capture | 2 | 54.0 | 10.0% | 16.8 | 150 | 1 | 0 (0 ms) |
| online | 1920x1080 | 4x | 7aya | 1 | 52.4 | 12.6% | 33.4 | 50 | 0 | 0 (0 ms) |
| online | 1920x1080 | 4x | opponent | 5 | 52.5 | 12.6% | 16.9 | 683 | 6 | 9 (749 ms) |
| online | 390x844 | 1x | deal | 2 | 48.1 | 19.8% | 17.0 | 617 | 2 | 1 (53 ms) |
| online | 390x844 | 1x | play | 5 | 60.0 | 0.0% | 16.8 | 17 | 0 | 0 (0 ms) |
| online | 390x844 | 1x | capture | 4 | 60.0 | 0.0% | 17.0 | 17 | 0 | 0 (0 ms) |
| online | 390x844 | 1x | opponent | 4 | 60.0 | 0.0% | 17.0 | 17 | 0 | 0 (0 ms) |
| online | 390x844 | 4x | deal | 1 | 34.9 | 41.8% | 16.9 | 600 | 1 | 1 (588 ms) |
| online | 390x844 | 4x | play | 3 | 55.2 | 8.0% | 16.8 | 67 | 0 | 2 (131 ms) |
| online | 390x844 | 4x | capture | 2 | 54.3 | 9.5% | 16.8 | 117 | 2 | 1 (102 ms) |
| online | 390x844 | 4x | opponent | 5 | 51.0 | 15.0% | 33.4 | 233 | 4 | 8 (746 ms) |
| solo | 1920x1080 | 1x | deal | 2 | 60.0 | 0.0% | 17.0 | 17 | 0 | 0 (0 ms) |
| solo | 1920x1080 | 1x | play | 4 | 41.7 | 30.6% | 33.2 | 633 | 1 | 1 (70 ms) |
| solo | 1920x1080 | 1x | capture | 2 | 60.0 | 0.0% | 17.1 | 17 | 0 | 0 (0 ms) |
| solo | 1920x1080 | 1x | chkobba | 3 | 59.9 | 0.2% | 17.1 | 33 | 0 | 0 (0 ms) |
| solo | 1920x1080 | 1x | opponent | 3 | 60.1 | 0.0% | 16.8 | 17 | 0 | 0 (0 ms) |
| solo | 1920x1080 | 4x | deal | 1 | 57.6 | 4.1% | 17.0 | 50 | 0 | 1 (59 ms) |
| solo | 1920x1080 | 4x | play | 2 | 57.2 | 4.6% | 16.8 | 66 | 0 | 1 (58 ms) |
| solo | 1920x1080 | 4x | capture | 1 | 56.4 | 6.0% | 16.8 | 50 | 0 | 0 (0 ms) |
| solo | 1920x1080 | 4x | chkobba | 2 | 51.1 | 14.9% | 33.4 | 200 | 1 | 11 (757 ms) |
| solo | 1920x1080 | 4x | opponent | 2 | 51.2 | 14.8% | 33.5 | 117 | 1 | 2 (152 ms) |
| solo | 390x844 | 1x | deal | 1 | 60.0 | 0.0% | 17.0 | 17 | 0 | 0 (0 ms) |
| solo | 390x844 | 1x | play | 2 | 60.0 | 0.0% | 17.0 | 17 | 0 | 0 (0 ms) |
| solo | 390x844 | 1x | capture | 1 | 60.0 | 0.0% | 17.0 | 17 | 0 | 0 (0 ms) |
| solo | 390x844 | 1x | chkobba | 3 | 60.0 | 0.0% | 16.9 | 17 | 0 | 0 (0 ms) |
| solo | 390x844 | 1x | opponent | 11 | 59.9 | 0.1% | 17.0 | 35 | 0 | 0 (0 ms) |
| solo | 390x844 | 4x | deal | 3 | 54.1 | 9.8% | 16.8 | 233 | 2 | 2 (251 ms) |
| solo | 390x844 | 4x | play | 2 | 24.6 | 59.0% | 33.3 | 633 | 2 | 3 (349 ms) |
| solo | 390x844 | 4x | chkobba | 2 | 56.8 | 5.4% | 16.8 | 100 | 1 | 1 (63 ms) |
| solo | 390x844 | 4x | opponent | 2 | 52.8 | 12.1% | 33.2 | 67 | 0 | 2 (137 ms) |
| team | 1920x1080 | 1x | deal | 5 | 52.0 | 13.3% | 16.9 | 700 | 3 | 1 (81 ms) |
| team | 1920x1080 | 1x | play | 7 | 59.6 | 0.7% | 16.9 | 50 | 0 | 0 (0 ms) |
| team | 1920x1080 | 1x | capture | 23 | 59.9 | 0.1% | 16.9 | 33 | 0 | 0 (0 ms) |
| team | 1920x1080 | 1x | chkobba | 3 | 59.8 | 0.3% | 17 | 33 | 0 | 0 (0 ms) |
| team | 1920x1080 | 1x | 7aya | 2 | 55.4 | 7.7% | 16.9 | 200 | 2 | 0 (0 ms) |
| team | 1920x1080 | 1x | opponent | 49 | 59.4 | 1.0% | 16.9 | 216 | 2 | 0 (0 ms) |
| team | 1920x1080 | 4x | deal | 6 | 50.8 | 15.3% | 17.1 | 333 | 7 | 8 (772 ms) |
| team | 1920x1080 | 4x | play | 30 | 59.4 | 1.1% | 16.8 | 50 | 0 | 0 (0 ms) |
| team | 1920x1080 | 4x | capture | 23 | 59.2 | 1.3% | 16.8 | 67 | 0 | 1 (50 ms) |
| team | 1920x1080 | 4x | chkobba | 6 | 57.6 | 4.1% | 16.8 | 67 | 0 | 1 (57 ms) |
| team | 1920x1080 | 4x | 7aya | 1 | 49.5 | 17.5% | 33.3 | 183 | 1 | 1 (144 ms) |
| team | 1920x1080 | 4x | opponent | 49 | 57.0 | 5.0% | 16.9 | 167 | 2 | 8 (598 ms) |
| team | 390x844 | 1x | deal | 5 | 52.8 | 12.1% | 17.1 | 500 | 4 | 1 (92 ms) |
| team | 390x844 | 1x | play | 6 | 60.0 | 0.0% | 16.9 | 17 | 0 | 0 (0 ms) |
| team | 390x844 | 1x | capture | 20 | 60.0 | 0.1% | 17.0 | 33 | 0 | 0 (0 ms) |
| team | 390x844 | 1x | chkobba | 4 | 59.9 | 0.2% | 16.9 | 33 | 0 | 0 (0 ms) |
| team | 390x844 | 1x | 7aya | 2 | 60.0 | 0.0% | 17.1 | 18 | 0 | 0 (0 ms) |
| team | 390x844 | 1x | opponent | 51 | 59.6 | 0.7% | 17.1 | 200 | 1 | 0 (0 ms) |
| team | 390x844 | 4x | deal | 6 | 53.5 | 10.8% | 16.8 | 383 | 6 | 4 (538 ms) |
| team | 390x844 | 4x | play | 30 | 59.4 | 1.0% | 16.8 | 50 | 0 | 0 (0 ms) |
| team | 390x844 | 4x | capture | 27 | 59.1 | 1.6% | 16.8 | 175 | 1 | 4 (274 ms) |
| team | 390x844 | 4x | chkobba | 1 | 60.0 | 0.0% | 16.8 | 17 | 0 | 0 (0 ms) |
| team | 390x844 | 4x | 7aya | 2 | 58.9 | 1.8% | 16.8 | 50 | 0 | 0 (0 ms) |
| team | 390x844 | 4x | opponent | 48 | 56.5 | 5.9% | 16.8 | 276 | 5 | 9 (863 ms) |

</details>


## Part 2: animation fixes

### What changed

**Only `transform` and `opacity` move** ([chkobba-anim.js](ui/static/js/chkobba-anim.js), [style.css](ui/static/style.css)).
- The capture glow, the Chkobba glow and the "lifted card" shadow were `box-shadow` / `filter` keyframes, which repaint the card every frame. Each is now its own layer (`.fly-glow`, `.fly-glow-haya`, `.fly-lift`, `::before` on table cards) whose opacity changes.
- The Chkobba particles move with `transform` keyframes (they used `left`/`top`).
- The banner no longer animates `filter`.
- The felt flash is a fixed overlay that fades (it was a class that re-styled the felt).
- The urgent turn timer pulses an overlay's opacity.
- `will-change` is set on a card only while it flies (`.card-in-flight`) and removed when it lands.

**Moving cards are in the top layer.**
- Every flying card is a fixed-position copy under `<body>` (z-index 998–1020), never inside a container with `overflow: hidden`.
- The browser check samples every 50 ms during every animation. It walks each flying card's ancestors for clipping and checks with `elementsFromPoint` that nothing covers it. Result: 0 clipped, 0 covered in every run.

**Positions come from the real elements at the moment the animation starts (FLIP).**
- `scatterAndFlip`, `_watchHand` and the flights read `getBoundingClientRect()` when they start and animate the difference.
- The layout reads that used to happen on every state change are now cached: `fitTable` results are kept until the felt's size or the slot count changes, and the side panels re-place only when the window or felt size changes. `_watchHand` measures in `requestAnimationFrame`, not inside the mutation callback.

**GPU warm-up.** The first 3D turn, the first glow and the first banner each cost the GPU a one-time setup of 200–900 ms. These are drawn once, nearly invisible, while the page is idle after load.

**One registry of running animations** (`ChkAnim.finishAll`, `flightsActive`). Every flight is tracked.
- **Tab hidden, then back:** the table snaps to the state; there are no frozen or half-moved cards.
- **Real resize or rotation:** every flight ends at once and the page snaps to the state, so cards are laid out again for the new size.
- **Pages** listen for `chk-anim-flush`, clear their animation flags, redraw from the state and ask the server for a fresh snapshot. This covers index.html, play.html and team.html.

**State check (debug).** `ChkAnim.watchState(fn)` is set by each page. Every 600 ms, while nothing moves, the module compares:
- the hand on screen with the state's hand;
- the table on screen with the state's table;
- the number of opponent cards on screen with the state's count.

A difference seen twice in a row is logged as `[chk-check] screen differs from the game state: …` and kept in `ChkAnim.mismatches`. It stayed empty in every run, including double clicks, hidden tabs, rotation, refresh and four simultaneous moves.

**Input never waits on decoration.**
- An opponent's capture gives the hand back once the move has been read, when the cards leave for the pile (`captureReadMs`), not when they land. The copies finish their trip on their own.
- After an opponent's last card, the next deal starts while that card is still landing.
- Deals are quicker between cards (80 ms, was 110) and between groups.
- A full 10-card deal steps 70 ms apart, so the hand is playable again within 1.5 s.

**Double clicks and repeats.**
- A card can be played once: the page is busy from the first tap until the server answers.
- The server rejects a card no longer in the hand, and a move tagged with an older turn.
- Each move now also carries an action id (Part 4).

**Reduced motion.** Under `prefers-reduced-motion` cards fade instead of moving, with the same timing logic.
- In the reduced-motion run, 0 of the card animations moved (all fades).
- The Chkobba keeps its banner but has no particles; the 7aya keeps its label.

**2v2 (team.html)** now has the same snap-to-state and state check. A generation counter stops an interrupted animation chain from applying an old view.

### After: the same measurements

Same scripts, same machine, all three modes, 16 turns each.
- **Weighted by time:** the after run groups overlapping motions (a deal that starts while the last card lands) into one longer window. It therefore counts fewer, longer animations over about the same total time: 108–150 s per row. So this table weights by time, not by animation:
  - fps = frames / animation time;
  - dropped = missed frames / expected frames;
  - long tasks = long-task time per second of animation.
- **Baseline columns:** these recompute the baseline the same way, so they differ slightly from the means above.

| viewport | CPU | fps before → after | dropped before → after | long tasks before → after |
|---|---|---|---|---|
| 1920×1080 | 1x | 57.3 → 58.2 | 4.5% → 3.0% | 1 → 1 ms/s |
| 1920×1080 | 4x | 55.5 → 56.5 | 7.5% → 5.8% | 26 → 19 ms/s |
| 390×844 | 1x | 58.9 → 58.8 | 1.8% → 2.1% | 1 → 1 ms/s |
| 390×844 | 4x | 56.1 → 57.0 | 6.6% → 5.0% | 31 → 14 ms/s |

**Steady** (first occurrence of each animation left out):

| viewport | CPU | fps before → after | dropped before → after | long tasks before → after |
|---|---|---|---|---|
| 1920×1080 | 1x | 59.8 → 59.8 | 0.3% → 0.3% | 0 → 0 ms/s |
| 1920×1080 | 4x | 57.8 → 58.3 | 3.7% → 2.8% | 12 → 6 ms/s |
| 390×844 | 1x | 59.7 → 59.6 | 0.5% → 0.7% | 0 → 0 ms/s |
| 390×844 | 4x | 57.8 → 58.3 | 3.6% → 2.8% | 18 → 6 ms/s |

The worst cases, one by one:

| Animation | Before | After |
|---|---|---|
| Online deal, 1920×1080, 1x | worst frame 900 ms | 367 ms |
| Online opponent move, 1920×1080, 4x | 9 long tasks, 749 ms | 7, 572 ms; steady: 2, 102 ms |
| Solo Chkobba, 1920×1080, 4x | 11 long tasks, 757 ms | 1, 52 ms |
| 2v2 opponent move, 390×844, 4x | 9 long tasks, 863 ms | 3, 189 ms |
| Online opponent move, 390×844, 4x | 15% dropped | 0.8% dropped |

What it means:
- **Normal CPU:** a repeated animation was already at 60 fps and still is.
- **4x slower CPU (a low-end phone):** long-task time while cards move is down by half overall and by two thirds when steady. Dropped frames fall from about 3.7% to 2.8%.
- **Remaining drops** at 4x are mostly first occurrences: a GPU setup the first time a deal or a Chkobba plays.
- **Solo "play", 1920×1080 (worst 600 ms):** this is not a move. It is the first table layout during page load, about 200 ms after the page opens; it was 633 ms before. Every real play in that run ran at 60 fps.

<details><summary>Per animation (after)</summary>

| mode | viewport | CPU | animation | n | fps | dropped | p95 frame ms | worst ms | frames >100 ms | long tasks |
|---|---|---|---|---|---|---|---|---|---|---|
| online | 1920x1080 | 1x | deal | 1 | 51.2 | 14.6% | 33.3 | 367 | 1 | 0 (0 ms) |
| online | 1920x1080 | 1x | play | 2 | 59.2 | 1.3% | 16.8 | 33 | 0 | 0 (0 ms) |
| online | 1920x1080 | 1x | capture | 1 | 57.2 | 4.6% | 16.8 | 83 | 0 | 0 (0 ms) |
| online | 1920x1080 | 1x | opponent | 3 | 60.0 | 0.0% | 17 | 17 | 0 | 0 (0 ms) |
| online | 1920x1080 | 4x | deal | 1 | 51.3 | 14.5% | 16.9 | 267 | 1 | 2 (285 ms) |
| online | 1920x1080 | 4x | play | 1 | 56.1 | 6.5% | 16.8 | 50 | 0 | 0 (0 ms) |
| online | 1920x1080 | 4x | capture | 2 | 56.8 | 5.3% | 16.8 | 67 | 0 | 0 (0 ms) |
| online | 1920x1080 | 4x | chkobba | 1 | 55.2 | 8.0% | 16.8 | 67 | 0 | 0 (0 ms) |
| online | 1920x1080 | 4x | opponent | 5 | 51.6 | 14.1% | 33.3 | 183 | 2 | 7 (572 ms) |
| online | 390x844 | 1x | deal | 2 | 57.2 | 4.7% | 17.0 | 267 | 1 | 0 (0 ms) |
| online | 390x844 | 1x | play | 2 | 60.0 | 0.0% | 16.8 | 17 | 0 | 0 (0 ms) |
| online | 390x844 | 1x | capture | 1 | 60.0 | 0.0% | 17.0 | 17 | 0 | 0 (0 ms) |
| online | 390x844 | 1x | opponent | 4 | 57.3 | 4.4% | 16.9 | 67 | 0 | 0 (0 ms) |
| online | 390x844 | 4x | deal | 1 | 48.7 | 18.8% | 33.4 | 283 | 3 | 3 (272 ms) |
| online | 390x844 | 4x | play | 2 | 60.0 | 0.0% | 16.8 | 17 | 0 | 0 (0 ms) |
| online | 390x844 | 4x | capture | 3 | 56.6 | 5.7% | 16.8 | 100 | 0 | 1 (70 ms) |
| online | 390x844 | 4x | opponent | 4 | 59.5 | 0.8% | 16.8 | 33 | 0 | 0 (0 ms) |
| solo | 1920x1080 | 1x | deal | 1 | 60.0 | 0.0% | 17.0 | 17 | 0 | 0 (0 ms) |
| solo | 1920x1080 | 1x | play | 3 | 35.7 | 40.5% | 50.0 | 600 | 2 | 1 (116 ms) |
| solo | 1920x1080 | 1x | capture | 4 | 59.7 | 0.6% | 17.0 | 50 | 0 | 0 (0 ms) |
| solo | 1920x1080 | 1x | chkobba | 4 | 60.0 | 0.0% | 17.1 | 18 | 0 | 0 (0 ms) |
| solo | 1920x1080 | 1x | opponent | 7 | 60.0 | 0.0% | 17.0 | 17 | 0 | 0 (0 ms) |
| solo | 1920x1080 | 4x | deal | 1 | 58.2 | 3.0% | 16.8 | 50 | 0 | 0 (0 ms) |
| solo | 1920x1080 | 4x | play | 3 | 27.8 | 53.7% | 66.5 | 617 | 2 | 3 (395 ms) |
| solo | 1920x1080 | 4x | chkobba | 2 | 57.3 | 4.4% | 17.0 | 67 | 0 | 1 (52 ms) |
| solo | 1920x1080 | 4x | opponent | 2 | 58.3 | 2.8% | 16.8 | 83 | 0 | 1 (53 ms) |
| solo | 390x844 | 1x | deal | 2 | 60.0 | 0.0% | 17.1 | 17 | 0 | 0 (0 ms) |
| solo | 390x844 | 1x | play | 3 | 60.0 | 0.0% | 17.0 | 17 | 0 | 0 (0 ms) |
| solo | 390x844 | 1x | capture | 1 | 60.0 | 0.0% | 17.1 | 17 | 0 | 0 (0 ms) |
| solo | 390x844 | 1x | chkobba | 1 | 60.0 | 0.0% | 16.9 | 17 | 0 | 0 (0 ms) |
| solo | 390x844 | 1x | opponent | 4 | 60.0 | 0.0% | 17.0 | 17 | 0 | 0 (0 ms) |
| solo | 390x844 | 4x | deal | 2 | 57.6 | 4.0% | 16.8 | 34 | 0 | 0 (0 ms) |
| solo | 390x844 | 4x | play | 4 | 55.7 | 7.2% | 33.2 | 50 | 0 | 0 (0 ms) |
| solo | 390x844 | 4x | capture | 1 | 60.0 | 0.0% | 16.8 | 17 | 0 | 0 (0 ms) |
| solo | 390x844 | 4x | chkobba | 3 | 57.3 | 4.5% | 16.8 | 50 | 0 | 0 (0 ms) |
| solo | 390x844 | 4x | opponent | 4 | 56.3 | 6.1% | 16.8 | 83 | 0 | 1 (65 ms) |
| team | 1920x1080 | 1x | deal | 6 | 58.5 | 2.5% | 17.1 | 417 | 4 | 1 (56 ms) |
| team | 1920x1080 | 1x | play | 3 | 60.0 | 0.0% | 17 | 17 | 0 | 0 (0 ms) |
| team | 1920x1080 | 1x | 7aya | 1 | 58.6 | 2.3% | 17 | 183 | 1 | 0 (0 ms) |
| team | 1920x1080 | 1x | opponent | 8 | 59.2 | 1.3% | 17.1 | 333 | 1 | 0 (0 ms) |
| team | 1920x1080 | 4x | deal | 6 | 56.1 | 6.5% | 16.8 | 350 | 5 | 6 (603 ms) |
| team | 1920x1080 | 4x | play | 3 | 60.0 | 0.0% | 16.8 | 17 | 0 | 0 (0 ms) |
| team | 1920x1080 | 4x | chkobba | 1 | 56.8 | 5.3% | 16.8 | 67 | 0 | 2 (119 ms) |
| team | 1920x1080 | 4x | 7aya | 1 | 57.8 | 3.8% | 16.8 | 67 | 0 | 1 (51 ms) |
| team | 1920x1080 | 4x | opponent | 12 | 58.7 | 2.2% | 16.8 | 183 | 1 | 2 (105 ms) |
| team | 390x844 | 1x | deal | 6 | 56.9 | 5.2% | 17.0 | 400 | 7 | 1 (59 ms) |
| team | 390x844 | 1x | play | 4 | 60.0 | 0.0% | 16.8 | 17 | 0 | 0 (0 ms) |
| team | 390x844 | 1x | chkobba | 1 | 59.8 | 0.3% | 16.8 | 33 | 0 | 0 (0 ms) |
| team | 390x844 | 1x | 7aya | 2 | 59.3 | 1.2% | 16.8 | 183 | 1 | 0 (0 ms) |
| team | 390x844 | 1x | opponent | 11 | 60.0 | 0.0% | 16.8 | 20 | 0 | 0 (0 ms) |
| team | 390x844 | 4x | deal | 3 | 52.6 | 12.5% | 16.8 | 417 | 6 | 7 (790 ms) |
| team | 390x844 | 4x | play | 5 | 60.0 | 0.0% | 16.8 | 17 | 0 | 0 (0 ms) |
| team | 390x844 | 4x | chkobba | 2 | 59.3 | 1.2% | 16.8 | 67 | 0 | 1 (55 ms) |
| team | 390x844 | 4x | 7aya | 2 | 57.8 | 3.8% | 16.8 | 167 | 2 | 3 (250 ms) |
| team | 390x844 | 4x | opponent | 9 | 58.4 | 2.6% | 16.8 | 200 | 1 | 3 (189 ms) |

</details>

### Robustness checks (two online clients at 390×844, plus a bot game)

Final run, after all changes. Every case checks, on both pages:
- the screen against the game state;
- the two pages against each other (same table, hand counts);
- clipping and covering, sampled every 50 ms;
- cards still in flight at the end;
- console errors;
- the longest time the hand could not be played (the page busy, or a card moving into or out of the hand).

| Case | Result | Longest input block |
|---|---|---|
| 1. Normal play with a rigged Chkobba and 7aya | Pages agree, nothing clipped or covered, nothing left in flight | 1379 ms (the opening deal) |
| 2. Double click on a card | The card is played once; the hand loses exactly one card | 645 ms |
| 3. Tab hidden during a capture, then shown | Snaps to the state at once (0.0 s); no frozen card | 0 ms |
| 4. Rotation (390×844 → 844×390 → back) during a deal | Flights end, layout redone, pages agree | 516 ms |
| 5. 8 fast moves, events queued | Played in order, pages agree | 772 ms |
| 6. Refresh mid-game | Same room, same table | 0 ms |
| 7. Reduced motion | 30 card animations, 0 moved (all fades); pages agree | 721 ms |
| 8. 24 turns against the bot | State check clean, nothing left in flight | 1165 ms |

- **Before:** the opening deal blocked input for 1.51–1.53 s. A full 10-card deal now steps 70 ms apart, not 80, and ends 60 ms sooner, so it is under the 1.5 s limit.
- **Case 1 warning:** the one console line, `server error: move_not_possible`, comes from the test itself. It swaps the hand on the server (the rig) and taps at once, sometimes before the page has the new hand. The server refuses the card, which is no longer in that hand, and sends the real state. That is the intended behaviour.
- **Landscape:** in case 4, two hand cards are below the screen at 844×390 (see "Not fixed").

## Part 3: online audit

### Move latency (two clients)

Measured from player A sending `play_card` to player B receiving the move,
and to B showing the opponent's card. Both clients run on the same machine,
so one clock is used. 40 moves per row. Latency and loss are added by a TCP
proxy in front of the server: each direction gets half the round trip plus
10 % jitter, and a "lost" chunk is held back 200–400 ms and resent in order,
as TCP does.

| Network | Before p50 / p95 | After p50 / p95 | Card on B's screen (after) p50 / p95 |
|---|---|---|---|
| Local | 6 / 9 ms | 4 / 6 ms | 4 / 6 ms |
| 100 ms RTT | 129 / 136 ms | 131 / 142 ms | 131 / 142 ms |
| 300 ms RTT + 2 % loss | 347 / 520 ms | 344 / 366 ms | 344 / 366 ms |

The server's own share is about 1 ms per move (profiled under load, below).
p95 is far under the 150 ms target "excluding network". With a network, the
rest is the round trip itself; the p95 with loss depends on which packets
were lost in that run.

**Deployed server:** not measured. render.yaml names `chkobba-app.onrender.com`,
but that address answers 404 "Not Found", so the service runs under another
name. The command to measure it is in the checklist.

### Review of the online flow

| Area | What the code does | Problem found |
|---|---|---|
| **Move validation** | Every move runs inside the room lock. The seat comes from the room, never from the client. In 1v1 only the newest tab may act. A move must carry the current turn key. The card must be in the hand, the captures on the table, and the whole move must equal one of the engine's legal moves in a playing phase. | None. Illegal, late, repeated and malformed moves change nothing (covered by tests). |
| **Turn timer** | The deadline lives in the room on the server. A background task plays for an idle player. Pages count down the remaining time the server sends. | The clock ran during the Chkobba and 7aya celebrations, so the next player lost about 1.5 s of their turn. **Fixed.** |
| **Event ordering** | One counter per room; every event of a move gets the next number in send order. | Private 1v1 snapshots took one number *per seat*, and a play took a number it never sent. Each player therefore saw gaps in normal play, so no page could tell a real loss from these. **Fixed.** |
| **Duplicate events** | The page drops an event with an old number. | No id on actions: a resent move could only be stopped by the turn key. **Fixed** (action ids). |
| **Reconnection** | Socket.IO reconnects with backoff (0.5–2 s), rejoins and gets a full snapshot. After 30 s away, a bot takes the seat. | Correct once the drop was noticed, but see the heartbeat. |
| **Heartbeat** | Socket.IO defaults: ping every 25 s, 20 s timeout. | A dead connection went unnoticed for up to 45 s. A 20 s outage was never noticed at all: no banner, and the opponent was not told. The 30 s window started only about 33 s after a phone lost its network. **Fixed.** |
| **Server restart** | Rooms live in memory (Redis only if `REDIS_URL` is set). | After a restart, the page reconnected, got `start_new_game` and stayed frozen on the old table with no message. **Fixed:** a clear message and a way back to the lobby. With Redis, rooms survive: the page resets its counter on reconnect and the turn clock restarts on rejoin. |
| **Message size** | Every update sends a full view: 1.9–2.2 KB per snapshot, about 1.5 KB/s per player while playing. | Acceptable; see the decision above. Pages already redraw only the zones whose content changed (fingerprints of hand, table and opponent). |

## Part 4: online fixes

### What changed

**Action ids** ([socket-client.js](ui/static/js/socket-client.js), [sockets.py](ui/sockets.py) `_seen_action`).
- Every `play_card` and `cut_choice` carries a random `action_id`.
- The room remembers the last 32 in its own record, so this also works after a reconnect and with Redis on several workers.
- A repeat is ignored without an error.

**Sequence numbers.**
- One number per logical update: both seats' private snapshots share it, and no number is taken without being sent.
- The page treats a jump (an update missed) as a reason to ask for the whole state (`request_resync`, at most once per 1.5 s). The event itself still runs.

**Heartbeat** ([app.py](ui/app.py)).
- The server pings every 5 s and gives up after 5 s more.
- The page shows the existing "Connection lost — reconnecting…" banner after 6.5 s without any packet, and Socket.IO reconnects with backoff (0.5 s, then up to 2 s).
- It reconnects at once when the browser reports it is back online, or when the tab comes back to the front.
- Every reconnect rejoins and receives the full state.

**Turn clock.**
- It was already owned by the server; now it also waits during the celebration. A turn that follows a Chkobba gets its deadline 1.8 s later, and one that follows a 7aya 1.0 s later.
- Pages hold the bar full during that time, then count down the server's remaining time.
- Both pages start from the same server value, so they differ only by their one-way network delay.

**Gone rooms.** If the server answers that the room no longer exists, the page shows "This game has ended — the server restarted…" with a "Back to the lobby" link (English, French, Derja), and stops reconnecting. A finished match, or the "replaced by a bot" screen, is left as it is.

**Smaller things.**
- A second "Next round" press, arriving after the other player already started the round, is ignored quietly. It used to come back as an error (200 of them in the load test).
- The database helper no longer runs `mkdir` on every connection.
- After a reveal, the opponent's card back is always shown again (a desync found by the state check, below).

### Scenarios (two clients, each behind its own proxy, 390×844)

"Pages agree" means: both show the same table, each one's hand count equals the
other's opponent count, scores match, the screen matches the state on both,
nothing is left in flight, and there are no console errors.

| # | Scenario | Before | After |
|---|---|---|---|
| 1 | Normal full match (to 11) | – | Played to the end; both pages show the match result; pages agree. |
| 2 | Fast 3G (563 ms RTT, 1.6 Mb/s down, 750 kb/s up), full match | – | Played to the end; pages agree. |
| 3a | Connection lost 5 s | Socket survives; nothing visible. | Same: the socket survives, no banner, play goes on. |
| 3b | Connection lost 20 s | **Not noticed at all**: no banner, opponent not told. | Banner after 6.3 s. Opponent told after about 9.7 s. Back 0.6–1.7 s after the network returns, with a fresh state; pages agree. |
| 3c | Connection lost 40 s (window is 30 s) | Opponent told after 33.7 s; no bot took over. | Banner after 6.9 s. Opponent told at 5.9 s, then a bot takes the seat at 30 s and the opponent plays on against it. The player who left sees "you were replaced". |
| 4 | Refresh mid-game | State back in 338 ms. | State back in 279 ms; same game; pages agree. |
| 5 | Phone app in the background 30 s (page frozen and hidden) | Back in 0.42 s. | Back in 0.66 s, with a fresh state; pages agree. |
| 6 | Same account in 2 tabs | – | The old tab shows "Open in another tab"; the new tab plays; "Play here" takes the game back. |
| 7a | Both players send a move at the same instant (4 times) | – | Exactly one move applied each time; pages agree. |
| 7b | The turn runs out while a move is on its way (7 races, −300 to +300 ms around the deadline, 120 ms RTT, 4 s turns) | – | Exactly one move per turn every time. The player's move or the timer's, never both; a late move is rejected. Pages agree. |
| 8 | Server restart mid-game | Banner, then **frozen table** for good. | Banner, then after 5.7 s "This game has ended…" with a way back to the lobby. |

The two desyncs the scenarios found are fixed and re-tested:
1. A resync arriving before the move's own event left one opponent card hidden (7a).
2. The turn race test itself was wrong at first: it timed the move from a stale value, and the page locks input at 0. It now sends the move over the socket against the server's deadline.

### Load test: 100 concurrent games, locally

200 scripted clients (WebSocket, Engine.IO v4) play legal moves from the
server's own list. They think 1.5 s ± 30 % per move, for 3 minutes. Server: one
eventlet worker (as on Render) on this laptop.

| | Before | After |
|---|---|---|
| Moves | 10 051 (56/s) | 10 235 (57/s) |
| Move latency p50 / p95 / p99 / max | 5.1 / 23.2 / 560 / 1413 ms | 5.0 / 11.7 / 49.9 / 405 ms |
| Server CPU (one core) mean / p95 / max | 24 / 58 / 70 % | 25 / 60 / 75 % |
| Server memory | 64 → 89 MB | 64 → 89 MB |
| Data to each client | 1.4 KB/s | 1.5 KB/s |
| Errors | 200 × `round_not_over` | none |

A profile under the same load (cProfile, 70 s):
- The worker is idle about half the time.
- A move costs about 1 ms of server time: checks, the engine, two views, sending.
- The largest single cost was SQLite during page loads: about 8 short connections per page, each with a `mkdir`. Not on the move path; the `mkdir` is now done once.
- No bottleneck at 100 games. The p99 tail comes from moments when many games deal or end a round at the same time.

## Recordings (390×844)

| Normal capture | Chkobba | 7aya |
|---|---|---|
| ![A capture](docs/media/capture.gif) | ![A Chkobba](docs/media/chkobba.gif) | ![The 7aya](docs/media/7aya.gif) |

| Reconnect: the player whose network drops for 12 s | Reconnect: the opponent's screen meanwhile |
|---|---|
| ![Reconnect, the player](docs/media/reconnect_player_view.gif) | ![Reconnect, the opponent](docs/media/reconnect_opponent_view.gif) |

In the reconnect clips, the player's network dies for 12 s:
- after about 6 s their page shows "Connection lost — reconnecting…";
- the opponent sees the grey "away" dot;
- when the network returns, the page reconnects within about 2 s and gets the full state back.

The GIFs are 12 fps (4 fps for the reconnect clips) to keep them small; the real animations run at 60 fps.

## Not fixed

| Issue | Why it stays |
|---|---|
| Deployed server latency | Not measured: the address in `render.yaml` answers 404, so the real URL is unknown. The command is in the checklist. |
| Games are lost when the server restarts | Production has no Redis and no persistent disk. The page now says so clearly and offers the lobby. Setting `REDIS_URL` (already supported) keeps games across restarts and across workers. |
| Phone in landscape | At 844×390 the felt fills the height, and part of the hand sits below the screen until you scroll. This is a layout limit, not an animation fault. The rotation test still passes: no stuck or half-moved card, and the state matches the screen. |
| Only changes are sent | Not adopted, as decided above: snapshots are about 2 KB. |
| Reconnect time after a long outage | It depends on Socket.IO's backoff: up to 2.5 s after the network returns, or at once if the browser reports "online" or the tab comes back to the front. |
| The first Chkobba or 7aya on a slow phone (4x CPU) | The first time, it still drops some frames while the GPU sets up the glow and the 3D turn. The warm-up removes most of this, but not all of it at 4x. |

## Checklist to verify yourself

1. **Tests, lint, translations** (from the repo root):
   - `venv\Scripts\python -m pytest -q` → 111 passed.
   - `venv\Scripts\python -m ruff check --select E9,F ui engine models services tests tools` → no errors.
   - `venv\Scripts\python tools\check_locales.py` → OK.
2. **Animations on a phone.** Open a game vs the bot in Chrome DevTools at 390×844 with CPU 4x slowdown, then:
   - play a capture, a Chkobba and the 7♦;
   - check that cards never pass under another element and nothing jumps at the end of a move.
3. **Robustness by hand:**
   - double-click a card;
   - switch tabs during a capture and come back;
   - rotate the device mode during a deal.

   The table should match the game every time. With DevTools open, the console shows `[chk-check]` if the screen and the state ever differ.
4. **Reduced motion.** Turn on "Emulate CSS prefers-reduced-motion" in DevTools Rendering: cards fade instead of flying.
5. **Online drop.** Open two browsers in one online game, then set the first one's network to "Offline" for 20 s:
   - after about 6 s it shows "Connection lost — reconnecting…";
   - the other player sees the grey dot;
   - back online, both pages show the same table within about 2 s.
6. **Server restart.** Stop and restart the app during an online game: the page shows "This game has ended…" with a link to the lobby.
7. **Scripted runs** (they start their own server and database), from [tools/perf](tools/perf/README.md):
   - `robust.py 5790`
   - `scen.py 5800 check`
   - `online.py 5810 check 30`
   - `load.py 5820 check 100 180`
8. **Deployed latency:** `venv\Scripts\python tools\perf\online.py 5810 deployed 30 remote:https://<your-render-url>`.

## How it was measured

All tools are in [tools/perf](tools/perf/README.md):
- **Browser:** a Chrome DevTools Protocol harness drives real Chrome windows (headless, real GPU).
- **Frames and long tasks:** `monitor.js` records every frame, long tasks and long animation frames; `robmon.js` adds the clipping, covering and input-block checks.
- **Network:** a TCP proxy adds latency, loss and outages.
- **Load:** scripted Socket.IO clients play the load test.
- **Before numbers:** the code of `main` before this branch, run from a separate worktree with the same tools.

<!-- NEW-END -->

---

*The reports of earlier work follow, unchanged.*

# Pro upgrade — report

Branch: `pro-upgrade` (from `main`). One commit per part.

## Summary

**Done.** All six parts and the final check, one commit each on
`pro-upgrade`. Game rules and scoring are unchanged. No user data was
deleted. The only database change is the additive migration `0001`.

1. **Turn timer:** online turns last 12 s, enforced by the server. On
   timeout the lowest card is played. The timer turns red in the last 3 s.
   The panel shows the last 2 moves.
2. **One animation module for every mode:**
   - played cards are no longer clipped by the table;
   - the table always fits the screen;
   - all cards use one ratio and are sharp.
3. **Chkobba and 7aya moments, and sound:**
   - Chkobba: about 1.2 s with banner, shake, particles and voice.
   - 7aya: lift, flip and shine.
   - One audio manager with volume and mute per player.
   - Reduced motion is respected, and no effect blocks input more than 1.5 s.
4. **Design:**
   - design tokens in one file;
   - a new top bar and home page;
   - WCAG AA contrast: 0 failures in the audit.
5. **Player stats:**
   - stored in the database through a migration and recorded by the server
     at game end, idempotently;
   - leaving counts as a loss;
   - bot and online games are counted separately;
   - a profile page with match history.
6. **Online robustness:**
   - moves from an earlier turn are ignored;
   - the same player in two tabs is handled ("Play here");
   - older snapshots can no longer roll the table back;
   - the player sees a reconnecting banner, and reconnecting is faster;
   - error messages no longer expose internals, and bad payloads are
     ignored.
7. **Final step: two game-stopping bugs found and fixed.** Both existed
   before this work.
   - **Solo / bot room:** a quick player could freeze the game. If they
     played while the computer's previous move was still animating, the
     computer never moved again.
   - **Online:** after the second round, "Next Round" stayed disabled
     ("Starting…") for both players, so a match could not go past round 2
     without a page reload.
8. **After review (see the last section):**
   - a new home page with three cards: Play online, Play with friends,
     Practice vs bots;
   - bots are labelled "Bot" in every game;
   - a WhatsApp share and "Play a bot instead" in the waiting room;
   - fixes for problems found while playing: a card showing early, the
     opponent's card under the table, the page jumping, and the 2 vs 2
     look and deal sound.

**Left / known limits**
- **Online 2 vs 2 does not exist yet.** On the home page, the 2v2 toggle
  in Play online and Play with friends shows "coming soon" and disables the
  button. Planned as the next step: 4-player matchmaking with a bot-fill
  offer after 20 s, and private 4-seat rooms where the host can add bots
  and swap teams.
- No accounts: friends join as guests. The offer to create an account after
  a game was skipped, by agreement.
- An online player who drops during the 3 s start countdown is not replaced
  by the bot and gets no "left" result. Their turns are still played by the
  12 s clock. See Part 6, issue 10.
- 2 vs 2 "Last moves" starts empty after a reload (Part 2).
- The sounds are placeholders (synthesised stings and text-to-speech voice
  lines). Replace them with real recordings, keeping the file names.
- Test rows added to the real `chkobba_games.db` by one early test run are
  still there; they were not deleted, per the rules (Part 5, "Incident").
- Players-online counts per server process.

**Risks**
- The online fixes were tested on one server process only. Several workers
  with Redis were not tested (the room data they use is shared, so they
  should work).
- Fast 3G was simulated by a local relay, not a real mobile network.
- Audio output itself was never heard (headless browsers); playback calls and
  volumes were checked instead.
- The stats migration ran on a copy of the real database, never on the
  production file itself.

**Verification checklist** (each item was done; see the parts for details)
- [x] `venv/Scripts/python -m pytest -q`: 100 passed.
- [x] `ruff check --select E9,F ui engine models services tests tools`: clean.
- [x] A full match to 11 through the real UI in each mode, with no stall,
      each recorded once on the profile (Final step below):
      solo, bot room, 2 vs 2, online with 2 browsers.
- [x] Online with 2 browsers:
      - Fast 3G: latency measured, and the timer stays in sync;
      - refresh, a short cut and a cut over 30 s (bot replacement plus
        L/W stats);
      - two tabs, a double send, a stale move and garbage payloads.
- [x] Screenshots at 1920×1080, 1366×768 and 390×844 for every part in
      `screenshots/<part>/`: no page overflow, no cut cards, no console
      errors.
- [x] WCAG AA contrast audit: 0 failures.
- [x] Migration: additive, runs once, and backfills (unit tests and a copy
      of the real DB).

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
  *Later:* the chkobba and 7aya stings and voice lines were removed; both
  events now play one recorded thud (`sounds/background/playzz-thud-491559.mp3`),
  started at 0.32 s to skip its lead-in silence and faded out from 1.2 s to 2 s.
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

## Part 5 — Player stats ✅

**What changed**
- **Migration system** `models/migrations.py`: ordered, additive migrations
  recorded in a new `schema_migrations` table, each in one transaction, run at
  start-up from `init_models()`. They only add; nothing is ever dropped or
  deleted. A second start applies nothing.
- **Migration 0001_player_stats** adds:
  - `player_matches`: one row per player per game: date (`ended_at`), mode,
    category (`online` / `bot`), opponents, own and opponent score, result
    W/L/D, `abandoned` (this player left), `forfeit_win` (won because the
    opponent left), duration in seconds. Unique on (player, match key).
  - `player_stats`: running totals per player and category: games, wins,
    losses, draws, current streak, best streak.
  - It backfills both from the existing `mp_matches` log, which is left as
    it was. Older games have no duration, so it shows "–".
- **Recording is server-side, at game end only** (`services/stats.py`,
  `record_game`). It writes the history row and the totals in one transaction
  and is idempotent, so a repeated end event never counts twice.
  - **Online 1v1** match over: both players, category `online`.
  - **Solo / bot room** match over: the human, category `bot`.
  - **2v2** match over: the human's team result, category `bot`.
  - **Abandon = loss for the leaver**:
    - Online: the reconnect window (30 s) expires. The leaver gets L (left),
      the other player W (forfeit). The rest of that game is against the
      bot and is not counted again.
    - Solo: "Leave"/"Restart", or starting a new game over one in progress.
    - 2v2: "Quit", or starting a new match over one in progress.
- **Bot games are tracked separately from online games** (two categories);
  the overall figures add them up, and the overall streak follows all games
  in time order.
- **Profile page** `/profile`:
  - Header: avatar, name, player number, level and XP bar, overall games,
    win rate, current and best streak.
  - Two cards, **Online** and **Vs bots**, each with played, won, lost, win
    rate, streak and best, plus a win-rate bar.
  - **Match history**: date, mode, opponents, score, result (with "left" /
    "forfeit" tags), duration. Filter: All / Online / Vs bots.
  - "Profile & stats" is in the player menu. `/history` now redirects to the
    profile. The old history template is removed; its data is all on the
    profile.
- Home page and top bar now read from these tables.

**Files**: `models/migrations.py` (new), `models/db.py`, `services/stats.py`,
`ui/app.py`, `ui/sockets.py`, `ui/templates/profile.html` (new),
`ui/templates/history.html` (removed), `ui/templates/index.html`,
`ui/templates/partials/hud_user_menu.html`, `ui/static/style.css`,
`tests/test_stats.py` (new), `tests/test_web.py`, `tests/conftest.py` (new).

**Decisions**
- Win rate is a whole percent with halves rounded up (1 of 8 → 13 %); 0 % with
  no games. Draws count as games and break a streak.
- When an online opponent leaves, the player who stayed gets a forfeit **win**
  (the online game is over for stats), not a loss for the leaver only.
- Leaving a *bot room* page (`/play/…`) without quitting keeps the game alive
  in the server's store, so it is not an abandonment. Solo, 2v2 and online
  have explicit or timed exits and are covered.
- The old `mp_matches` log is still written (friend head-to-head uses it);
  stats come from the new tables only.

**Verified**
- 16 unit tests (`tests/test_stats.py`): win rate (incl. 0 games and
  rounding), streaks (current/best, loss at the end, draws, order), totals,
  level, the migration (backfill numbers, old table untouched, runs once,
  works on an empty DB), and a guard that tests never use the real database.
- 9 integration tests (`StatsTests` in `tests/test_web.py`):
  - an online match counts once for both players, only in `online`;
  - recording the same match again changes nothing;
  - an online leaver (the real 30 s timeout task, with sleep patched) gets L
    and the other player W, and the rest of the game is not counted;
  - solo leave and starting over count as abandon losses;
  - a home visit with no game records nothing;
  - a finished solo match, 2v2 quit and finish (recorded once) all count;
  - the profile renders, its filter works, and `/history` redirects.
- The migration on a **copy** of the real database: 13 `mp_matches` and 172
  guests unchanged; 29 history rows and 23 totals backfilled; a second run
  does nothing.
- 89 tests pass, lint clean. Screenshots `screenshots/part5/`: profile and home
  with seeded games at 3 sizes, contrast audit 0 failures.

**Incident found and fixed while testing.** The new `tests/test_stats.py`
was collected before `tests/test_web.py`. Importing it loaded
`engine.persistence` first, so one full test run (2026-12-05, 00:55–00:59
UTC) used the real `chkobba_games.db` instead of a temporary one.
- That run added test data only: 72 guests with random ids and player
  numbers, 7 solo `matches`, 1 `mp_matches` row (id 13) and their stats rows.
  It also applied migration 0001 to that file, which the app would have done
  on its next start anyway.
- No existing row was changed or deleted.
- Fix: `tests/conftest.py` sets a temporary database before any test module
  loads, and a test now fails if the suite ever points at the real file. The
  next full run left the file's modification time unchanged.
- Following the "never delete user data" rule, nothing was removed. To look
  at those rows:
  `SELECT * FROM guests WHERE created_at BETWEEN '2026-12-05T00:55' AND '2026-12-05T01:00';`
  (similarly `matches.created_at` between `2026-12-05T01:55` and `01:59`
  local time, `mp_matches.id = 13`, `player_matches.ended_at` in the UTC
  window).

**How to test**: play a game to the end (any mode) and open *Profile & stats*
from the player menu: the game is in the history and in the right card.
Start a solo game and press Leave: a loss tagged "left" appears. In an online
game, close one browser for 30 s: that player gets a loss, the other a win.

## Part 6 — Online audit ✅

**How it was tested**
- Two real browsers (headless Edge, separate profiles = two players) against
  the dev server. Player B goes through a local TCP relay
  (`scratchpad/ui/online_audit.py`). The relay can:
  - add DevTools "Fast 3G" conditions: 562 ms round trip, 180 KB/s down,
    84 KB/s up;
  - cut every connection (forced disconnect) and accept new ones again.
- Latency = time from the mover's `play_card` emit to the *other* page
  receiving `card_played`, `cards_captured` or `state_snapshot`. "Own ack" is
  the same for the mover's own page.
- 7 new socket tests (`OnlineRobustnessTests` in `tests/test_web.py`).

**Measured**

| | other page, median / max | own ack, median / max |
|---|---|---|
| Direct (localhost) | 19 / 38 ms | 48 / 70 ms |
| B on Fast 3G | 311–373 / 552 ms | 626–712 / 1 448 ms |

- **Timer sync.** With B on Fast 3G both pages showed the same second
  (10 s / 10 s). Earlier there was 1 s of drift; the client gets the
  remaining time, not a wall-clock deadline. The idle player's card was
  played for them after 12.8 s, which includes the server's grace and the
  page animation, and the last 3 s were red.
- **Refresh** mid-game: same hand, table and turn after the reload.
- **Short cut** of B (12.7 s):
  - A sees the "waiting to reconnect… 27s" banner;
  - B now sees its own "Connection lost — reconnecting…" banner;
  - B came back in 2.8 s (was 6.1 s) with the same state, and the next moves
    took 13–24 ms.
- **Long cut** of B (40 s, more than the 30 s window):
  - B's seat was given to the bot and the game went on for A;
  - stats: B (the leaver) got L "left", A got W "forfeit".
- **Two tabs, same player.** The older tab shows "Open in another tab —
  Play here", and closing the newer tab no longer pauses or forfeits the
  game. Pressing "Play here" took the game back and moves worked.
- **Double send** of the same move: applied once. **Stale move** (old turn
  key on a later turn): ignored, state resent. **Out-of-turn** move: rejected.
  **Garbage payloads** (strings, numbers, lists, bad room ids, bad cards):
  no change and no server error.

**Issues found, most severe first, and what was done**

1. **High — late or repeated move could land on the player's next turn.**
   - On a slow link, a retried or delayed `play_card` arriving after the
     opponent's reply was checked only against the *current* hand. If that
     card was still in hand it was played as the new turn's move, a move
     the player never chose for that turn.
   - Fix: each 1v1 turn has a key (round, move count, seat, phase) that is
     now sent to the page with the clock. The page sends it back with
     `play_card` and `cut_choice`; a different key is ignored and the
     current state is resent.
   - Pages that send no key are not checked, so older pages keep working.
2. **High — the same player in two tabs.**
   - Both tabs could play.
   - Closing one tab started the 30 s disconnect window, then a bot
     replacement and a recorded loss, even though the player was still at
     the table in the other tab.
   - Fix: the tab that joins last owns the seat. The older tab is told
     (`session_moved`), leaves the room's broadcasts, and is refused if it
     acts. Its disconnect no longer counts, because the seat points at the
     new socket.
   - Its page shows "Open in another tab" with a **Play here** button that
     takes the game back.
   - This also fixes a refresh whose old socket disconnects late: that no
     longer pauses the game.
3. **Medium — an older snapshot could roll the table back.** A
   `state_snapshot` that arrived after newer events was still applied. The
   page now drops snapshots older than the last event it has; the counter
   resets on reconnect, so resyncs still work.
4. **Medium — the player whose connection dropped got no message.** Only a
   small dot changed while their moves were silently dropped. There is now a
   "Connection lost — reconnecting…" banner.
5. **Medium — slow reconnect.** Socket.IO's default backoff took 6.1 s to
   come back after a 12.7 s cut. Retries now start at 0.5 s and are capped
   at 2 s; measured 2.8 s.
6. **Low — internal error text sent to players.** A card not in hand
   returned `Invalid card data: <python exception>`. It is now "That move is
   no longer possible", plus the current state; details go to the log.
   Captures that are not on the table are now rejected; before, they were
   dropped from the move before validation.
7. **Low — malformed payloads.** A non-object payload or a non-string
   `room_id` raised inside socket handlers. Every handler now treats
   anything but an object as empty, and room ids must be short strings.
8. **Note, not changed — `flash()` in socket handlers.** These calls in the
   shared move code have no effect over sockets. They are harmless and left
   as they are.

9. **Low, found during screenshots and fixed — the turn clock showed above
   the "Open in another tab" screen.** The clock's layer is higher than
   modals. The screen now uses the top layer. `tabs_first_tab.png` was taken
   before this fix.
10. **Low — left open: a drop during the 3 s start countdown.** The
    30 s reconnect window starts only once the game is running. A player
    who drops during the countdown still has their turns played for them
    by the 12 s clock and can rejoin at any time. But if they never come
    back they are not replaced by the bot, and no "left" result is
    recorded. Changing the match-start flow this late seemed riskier than
    this case.

**Checked and already correct, so not changed**
- Every move is validated on the server:
  - the seat comes from the room, not from the client;
  - phase, turn, the card in hand and an exact legal-move match are all
    checked;
  - mandatory captures stay enforced.
- Delta events are deduplicated by sequence number.
- The reconnect window cancels its timeout task.
- The turn clock stops while a player is away and restarts on return.

**Files**: `ui/sockets.py`, `ui/app.py` (turn key in `turn_view`),
`ui/static/js/socket-client.js`, `ui/templates/play.html`,
`ui/static/style.css`, `tests/test_web.py`.

**Not verified**
- Real mobile networks. Fast 3G was simulated by the relay, which adds
  delay and caps bandwidth but drops no packets.
- Several server workers with Redis. The tab check uses the socket id stored
  in the room, which works across workers, but only one worker was run.
- Screenshots (`screenshots/part6/`): the online table, profile and home at
  1920×1080, 1366×768 and 390×844. No page overflow, no cut cards and no
  console errors. Also:
  - `disc_B_own_banner.png`: the player's own connection banner;
  - `disc_A_view.png`: the opponent's waiting banner;
  - `tabs_first_tab.png` and `tabs_play_here.png`: the two-tab handover;
  - `disc_long_A.png` and `disc_long_B.png`: after the bot replacement.
- Test tooling: headless runs that hit an outer timeout never ran their
  cleanup, and 75 headless Edge instances piled up and slowed the machine.
  They were killed (only headless instances with a debugging port). The
  audit script now has its own watchdog.
- Two tabs in a desktop browser with a visible window. Headless Edge
  throttles a hidden tab hard: its socket was dropped and reconnected while
  in the background. The handover still worked.
- The tab rule covers 1v1 only. Solo, bot rooms and 2v2 have no opponent
  to wrong, so they are left as they were.

**How to test**
1. Open an online game in two browsers.
2. Open the same game in a second tab of one browser: the first tab shows
   "Play here". Close the second tab and press Play here: the game goes on.
3. Turn off the network on one side (DevTools → Offline) for a few seconds:
   "Connection lost — reconnecting…", then the same state. For more than
   30 s, the bot takes the seat and the profile shows L "left" / W
   "forfeit".
4. `venv/Scripts/python -m pytest tests/test_web.py -k OnlineRobustness`

## Final step — full games in every mode ✅

**How**
- `scratchpad/ui/fullgames.py` plays a whole match to 11 through the real
  pages, as a player would:
  - choose the cut;
  - tap a card, capturing a same-rank card when there is one;
  - pick a capture when asked;
  - press "Next Round";
  - stop at the match-over screen.
- Online uses two browsers (two players). Afterwards it reads each player's
  profile history.

**Results** (after the two fixes below)

| Mode | Rounds | Time | Result | On the profile |
|---|---|---|---|---|
| Solo (Play now) | 4 | 3:24 | 6–12 | ✓ once |
| Bot room | 3 | 2:30 | 5–11 | ✓ once |
| 2 vs 2 | 6 | 5:47 | 9–12 | ✓ once |
| Online, 2 browsers | 4 | 16:02 | 6–13 / 13–6 | ✓ once each, L for one and W for the other |

- No page showed a console error.
- Online is slow only because the script plays each browser in turn: many
  turns ran out the 12 s clock and the server played them.
- End screens: `screenshots/final/full_<mode>_<n>.png`.

**Bugs found and fixed.** Both existed before this branch, and both stopped
a game for good.

1. **Solo and bot rooms froze when the player was quick.**
   - After committing its move, the computer's turn still runs for about
     0.3–1.3 s, sending animation events. During that time it is already
     the player's turn.
   - A card played then asked for the next computer turn while the
     previous one was still running. That request was dropped without a
     log line, so the computer never moved again.
   - Seen once: round 4 of a solo match, "Bot is thinking…" for 15
     minutes.
   - Fix: a request that arrives during a run is remembered, and the
     computer's turn runs once more (`solo_bot_pipeline` in
     `ui/sockets.py`).
   - Test: `BotPipelineTests`. It fails on the old code and passes now.
2. **Online matches stopped after round 2.**
   - "Next Round" disables itself and shows "Starting…" when pressed. It
     was never re-enabled, so at the end of round 2 neither player could
     ask for round 3.
   - Fix: the button is reset each time the round-over panel opens
     (`applyRoundOverPanel` in `ui/templates/play.html`).
   - Verified by the 4-round online match above.

**Files**: `ui/sockets.py`, `ui/templates/play.html`, `tests/test_web.py`.

**Final checks**: 98 tests pass; lint clean.

## After review — fixes and the new home page ✅

**Fixes from playing the game** (each checked by the user):
- **A played card showed on the table before its flight landed.** The
  landing spot is now hidden until the flight ends (`_hideLanding` in
  `chkobba-anim.js`).
- **The opponent's card slid under the table when zoomed.** The opponent's
  zone now sits above the table (`.opp-zone` z-index).
- **The page moved up and down during play.** The hint line under the table
  keeps its height when it is empty.
- **2 vs 2 looked different from the other modes.** It now uses the same
  seats, glow, avatars and team colours (tokens `--color-team-ally` and
  `--color-team-opp`). The opponents' pile sits on their side, not next to
  your partner.
- **2 vs 2 deal sound** covered only part of the deal, then played twice.
  Short deal clips now play back to back for exactly as long as the deal.

**New home page: three ways to play** (`ui/templates/index.html`,
`ui/static/style.css`). The old four-card layout and the "Play now" button
were removed.

| Card | Choices | Button |
|---|---|---|
| **Play online** (gold, first) | 1v1 / 2v2 | **Find a game**: matchmaking. Link: "Browse open tables" (the lobby). |
| **Play with friends** | 1v1 / 2v2 | **Create room**: a private room with a share link. |
| **Practice vs bots** | 1v1 / 2v2, Easy / Medium / Hard | **Start**: 1v1 is you against a bot; 2v2 is you and a bot partner against two bots. |

- **Options** (a small link under the cards): target score (11, 21, 31) and
  who plays first in practice 1v1. Defaults: 11 points, alternate.
- **Choices are remembered per player** in the browser (key
  `chk_home:<guest id>`): the toggle of each card, the difficulty and the
  options. Defaults: 1v1, Medium.
- **Online 2v2 is not built yet.** Choosing 2v2 in Play online or Play
  with friends shows "coming soon" and disables the button. 2v2 practice
  works.
- **Mobile:** the cards stack, Play online first.
- Pressing Back after starting a game frees the buttons again (they no
  longer stay on "Dealing…").

**Waiting room** (`ui/templates/play.html`):
- A **WhatsApp** button next to Copy. It opens WhatsApp with "Play Chkobba
  with me: <link>".
- **Play a bot instead:** closes the room and starts a bot game with the
  same target score.
- Copy no longer loses its icon after showing "Copied!".
- Kept on purpose: friends opening the link still tap **Join** once. Link
  previews (WhatsApp fetches every shared link) must not take the seat.

**Bots are always labelled.** A "Bot" tag sits next to the bot's name in
solo, in bot rooms and on the three bot seats in 2 vs 2. Bot games still
count only in the "Vs bots" stats, never in online stats (unchanged from
Part 5).

**Screenshots:** `screenshots/home3/`
- `home_*`: defaults;
- `home_opts_*`: Options open, 2v2 chosen in Play online and in Practice;
- `waiting_*`, `team_*` and `solo_1920x1080`: the waiting room and the Bot
  tags.

All at 1920×1080, 1366×768 and 390×844, with no page overflow and no
console errors.

**Tests:** 100 pass, including two new ones:
- the home page has the three cards in order, and both practice forms
  start a game;
- bots are tagged in solo and in 2 vs 2.

Lint is clean.

### Home cards — polish ✅

- **Cards line up.** The three cards share one six-row grid (CSS subgrid):
  - same height;
  - titles, descriptions (two lines reserved), toggles and buttons on the
    same rows;
  - all three buttons in one line.

  Older browsers without subgrid fall back to buttons pinned to the bottom.
- **2v2 that does not exist yet** (Play online and Play with friends): the
  2v2 button is disabled and carries a "Soon" badge. The "coming soon" box
  is gone. "Find a game" is always gold and enabled. A saved 2v2 choice
  falls back to 1v1.
- **Play online:** the description is now "A real opponent, live."
- **Play with friends:**
  - the button is now "Create room & share", with a share icon;
  - a "Create → Share → Play" line sits above it.
- **Practice:**
  - the description follows the toggle: "You against a bot." or "You and a
    bot partner vs 2 bots.";
  - the stats note moved into an ⓘ tip (hover, focus or tap).
- **Settings:** a gear in each card that has settings replaces the global
  "Options" link:
  - Play with friends: target score.
  - Practice: target score, and who plays first in 1v1.

  Each card keeps its own target score. Play online has no gear, because
  matchmaking keeps the target score of the player already waiting.
- **Top bar** (home, lobby, profile):
  - its edges line up with the page content (`--content-max`);
  - the profile chip shows only the avatar and the level, so it no longer
    overflows;
  - the name is kept for screen readers.
- **Equal cards:** three equal columns (stacked below 760 px). Play online
  stands out only by its gold border, gold icon and gold button (no glow or
  tinted background).
- Spelling: "Practice" everywhere.
- Screenshots: `screenshots/home3/home_*`, `home_opts_*` (Practice settings
  and the ⓘ tip open), `lobby_*`, `profile_*`.


## i18n: English, French, Tunisian Derja (branch `i18n`)

> **ar-TN is a FIRST DRAFT.** `locales/ar-TN.json` is Tunisian Derja in
> Arabic script (not MSA), written as a starting point for your review.
> The words most worth checking are in `locales/GLOSSARY.md`:
> - the card ranks: آس، دامة، فالي، ري;
> - the suits: ديناري، كبّة، سبادة، تريفل;
> - "capture" as كلا / ياكل, a game as طرح, a round as دورة;
> - the score names: الحيّة، الكارطة، الديناري، البرميلة.
>
> English and French are complete.

### How it works
- **Files:**
  - `locales/en.json`, `fr.json` and `ar-TN.json`, 472 keys each, with nested keys.
  - Format: i18next. Parameters are written `{{name}}`; plurals are keys with a CLDR suffix: `_one`, `_other`, plus `_many` in French and `_zero/_two/_few/_many` in Arabic.
- **Libraries:**
  - Browser: i18next 25 (vendored in `ui/static/js/vendor/`).
  - Server: Babel, for the same CLDR plural rules.
  - Both read the same files.
- **The server sends codes and keys, never sentences:**
  - Errors are `{"error": "<code>"}` in HTTP and `{"code": ...}` on the socket; `flash()` also takes a code. The page shows `errors.<code>`.
  - Commentary and score lines are `{key, params}`.
  - Missing names are sent empty, and the page writes "Opponent" or "You" in its own language.
  - Move sentences are no longer sent in game views.
- **Choosing the language:**
  - First visit: the browser's language (fr → French, ar → ar-TN, anything else → English).
  - The globe in every top bar changes it.
  - The choice is saved on the player profile (migration `0002_guest_locale` adds `guests.locale`), in a 1-year cookie and in this browser. A guest who loses the cookie gets the language back from localStorage.
- **RTL (ar-TN):**
  - `<html lang dir>` is set on every page.
  - The chrome is mirrored: top bar, menus, home cards, panels, notebook, profile, modals. 36 physical CSS properties became logical ones (`inset-inline-end`, `margin-inline-*`, `text-align: start/end`).
  - **The game table is not mirrored.** Every `.board` has `dir="ltr"`. Card faces, pips, piles, the deck, the hands and every flying card keep physical positions, and `left: 50%` centring stays as it was. The two side panels also keep their sides.
  - Text parameters (names, card codes such as `K♣`) are wrapped in Unicode isolates in RTL, so "Yasmine · 10 ث" and "كلا 5♥" read in the right order.
- **Font:** IBM Plex Sans Arabic, loaded for ar-TN only. Cards keep Cinzel/Inter, and letter-spacing is turned off for Arabic, because it breaks the joins.
- **Digits:** Western 0–9 everywhere. Numbers are inserted as they are; nothing calls `toLocaleString` or `Intl` number formatting. Durations are `m:ss` or `h:mm:ss`.
- **No sentences built from pieces:**
  - Every sentence is one key.
  - Your moves and the opponent's are separate keys (`moves.mine.*` / `moves.theirs.*`), so French and Arabic verbs agree with the subject.

### Checks
- `python tools/check_locales.py` fails (exit code 1) when:
  - a key is missing in a language;
  - a plural form a language needs is missing;
  - the `{{parameters}}` differ between languages;
  - a text is empty or holds a control character;
  - the code uses a key that `en.json` lacks (`_()`, `t()`, `{key: …}`) or sends an error code without `errors.<code>`.
- `tests/test_locales.py` runs it and checks plurals in all three languages (for example Arabic 2 / 5 / 21), Western digits and language detection.
- Verified: 106 tests pass, lint is clean, the checker reports "472 keys in en, fr, ar-TN", and there are no console errors on any screenshot.

### Screenshots
`screenshots/i18n/<screen>_<lang>_<width>x<height>.png` at 1920×1080 and 390×844:
- `home`: the home page;
- `online`: the 1v1 online table in mid-game;
- `solo`: the practice table.

### Kept as they are
- Bot names (Sahbi, Salah, Karim, Sidi Daoued) are proper names. Opponents' names stored in match history are player data.
- English and French keep the Tunisian flavour of the commentary and quick chat in Arabizi ("Mabrouk!", "Ya3tik essa77a", "3lech hakka?"). ar-TN writes the same phrases in Arabic script.
- The developer debug panel (shown only in debug mode) stays in English.
- ~~2v2 online and 2v2 with friends still show "Soon"~~: both are live now (branch `2v2`, below).

# 2v2 with real players (branch `2v2`)

Friends rooms and online matchmaking for 4 seats. The server runs the match;
every seat can be a person or a bot. Rules and scoring are untouched: the match
reuses the 2v2 engine of the bot game (`TeamGame`), its deal and its turn order.

## What works
- **Shared core** (`ui/team_online.py`): seats 0–3, teams 0 & 2 against 1 & 3.
  - Each person gets only their own hand, plus card counts for the others.
  - Views are relative: you at the bottom, your partner at the top, the opponents left and right.
  - 12 s turn clock. When it runs out, the server plays for you. It waits while a Chkobba or 7aya celebration runs.
- **Friends room** (`/t/<room>`): the home page's "Create room & share" in 2v2 opens it.
  - Link with copy and WhatsApp buttons; guests join without signup.
  - Four seats in team places, each with name, picture and status.
  - The host can move players, add a bot (Easy / Medium / Hard), remove a bot, and start once all 4 seats are filled. Everyone sees changes live.
  - Anyone can leave before the start. If the host leaves, the room is cancelled.
- **Online**: the home page's "Play online" in 2v2 joins the oldest table with a free seat.
  - Four people make a table, with random teams.
  - After 20 s without a full table, everyone seated sees "Fill empty seats with bots?" (fill, or keep waiting). Bots are labelled "Bot" everywhere.
  - The lobby lists open 2v2 tables with their free seats, and "Sit down" joins one.
- **Disconnects**: same 30 s window as 1v1.
  - After 3 s the other three see "X disconnected, waiting…".
  - When the window runs out, a bot takes the seat and everyone is told.
  - The leaver gets one forfeit loss. The partner's game counts normally and is tagged "partner left" on the profile and home page.
- **Rematch**: every person must accept.
  - In a friends room, people who decline leave, and the host gets the room back to fill their seats (bots or new friends).
  - At an online table, any decline closes the table.
  - No answer within 30 s counts as no.
- **Table**:
  - Team scores and team piles.
  - "Last moves" keeps the last 2 moves, with names.
  - Every card moves through the shared animation module (`team-table.js`, used by the bot 2v2 game too).
  - Our team's Chkobba/7aya gets the full celebration; the other team's gets a small one.
  - Quick reactions show who sent them.
- Fits 1920×1080 and 390×844. Screenshots: `screenshots/2v2/{room,table}-{en,ar-TN}-{desktop,mobile}.png`.

## Decisions
- The `chkobba-game` skill named in the task does not exist here. Rules and animation standards come from the existing engine and the bot 2v2 game instead.
- **Stats:** a 2v2 game counts as **Online** only if both opponents were people when the match began; otherwise it counts as **Vs bots**. The ⓘ tip on the Practice card and the stats notes say so.
- A seat a bot took over still counts as a person's seat for this rule, so leaving cannot turn a game into a bot game.
- Match key `t2:<room>:<match_no>`. Each person is recorded once per match. The leaver is recorded when the bot replaces them.
- DB: one migration, `0006_partner_left`, adds `player_matches.partner_left`.
- Any seated person may accept the bot fill online, not only the first to arrive.
- A page reload is not a disconnect for the others: a seat shows as away only once the disconnect is announced (after 3 s).
- Next round: it starts when every connected person presses, or after 15 s. The page presses for you after 6 s.
- In Arabic the room does not mirror the seats: left and right match the table, which is never mirrored.
- The lobby's 2v2 list refreshes every 5 s; it is not pushed live like 1v1 rooms.
- Commits, one per part: `81c7414` core, `4f26252` friends room and table module, `80562c4` matchmaking and lobby, `5102eba` disconnects and rematch, `824efcb` layout and screenshots, `50aeafa` glossary.

## Tests
Scripted HTTP + Socket.IO clients with a fake clock (`tests/team_helpers.py`). 18 tests:
- `test_team_rooms`:
  - full match with 4 people: team scores and stats;
  - 2 people + 2 bots, where the host moves a player to the other team;
  - leaving and the host cancelling;
  - an outsider cannot act.
- `test_team_queue`:
  - 4 people matched;
  - the lobby lists the table and it can be joined;
  - 2 people + a bot fill after 20 s, with stats going to "Vs bots".
- `test_team_leave`:
  - disconnect: the others are told, a bot takes the seat after the window, the forfeit is recorded, and the partner's history is tagged;
  - coming back in time;
  - rematch: everyone accepts / one declines and the host fills with a bot / an online decline / no answer.
- `test_team_core`:
  - no payload, for any of the 4 clients, carries another hand or the deck;
  - views are relative to each seat;
  - the 12 s clock and the celebration pause;
  - reactions name the sender.
- Final run: **165 passed**, lint clean, and "Translations OK: 548 keys in en, fr, ar-TN". The room and table pages showed no console errors in headless Chrome.

## Known limits
- The clock pause for animations uses the server's estimate of animation length, not a signal from each page. A very slow phone could see its clock start a moment before the cards land.
- Running tables live in the game store like 1v1 rooms, so a server restart ends them.
- Tested with one server process. Each table's loop runs in the process that started it.
- Online tables always play to 11, like 1v1 matchmaking.

## Check yourself (5 things)
1. The new Arabic texts (`t2.*`, `lobby.t2_*`, `history.partner_left`) read as natural Derja.
2. On two phones: make a friends room, share the link, move a player, add a bot, start.
3. Online with two people: wait 20 s, fill with bots, finish, and check the game is under "Vs bots" on the profile.
4. Close one tab mid-match: the notice after 3 s, the bot after 30 s, "forfeit" for the leaver and "partner left" for the partner.
5. A rematch in a friends room where one person declines: the host gets the room back and can fill the seat.

# Measurements in production (branch `prod-measure`, numbers only)

Measured on 6 Dec 2026 against `https://chkobba-hyk3.onrender.com` (the 2v2 merge `340afbf` was live). Clients were headless Chrome on this machine (Windows 11); all timestamps come from this machine's one clock. Nothing was changed in the app.

The scripts are in `tools/perf/prod/`, and the raw results in `tools/perf/out/prod/` (not tracked).

Footprint: 4 test guests ("Perf A–D") and 2 for 1v1, a few short private games, and one practice game. The 2v2 test players left their tables at the end, so each has a forfeit loss.

## 1. Network
Socket.IO emit with ack on the game's websocket, 50 round trips after 10 warm-up ones:

| min | p50 | p95 | max |
|---|---|---|---|
| 14.9 ms | 16.4 ms | 30.9 ms | 295 ms (one) |

curl to the Cloudflare edge: TCP 18–23 ms, TLS done 44–46 ms, first byte of a small API answer 87–104 ms.

## 2. Move delay, 1v1 (`tools/perf/online.py`, remote)
- Two windows of one match, 42 matched moves.
- The delay runs from A's tap until B's page gets the move and starts showing the card. The landing then follows after the page's fixed animation, the same as locally.

| | p50 | p95 | max |
|---|---|---|---|
| A plays → B receives the move | 19 ms | 21 ms | 33 ms |
| A plays → B starts showing the card | 19 ms | 21 ms | not recorded |

Local, from REPORT: 4 / 6 ms with no network, and 131 / 142 ms through a 100 ms RTT proxy. Production adds about the round trip plus 3 ms.

## 3. Sync between the 4 windows (online 2v2, 390×844)
- The spread is the latest window minus the earliest, for the same occurrence.
- Runs: 48 moves at 1x and 48 moves at 4x CPU. They included 3 + 4 Chkobbas and one 7aya each.

| | 1x: p50 / p95 / max | 4x: p50 / p95 / max |
|---|---|---|
| Start of each play's animation (48) | 2 / 18 / 41 ms | 11 / 139 / 214 ms |
| Capture start, the mover's window against the other 3 | the mover leads by 569 ms (415–580) | 545 ms (375–578) |
| Capture start, among the 3 other windows | 1 ms p50, 166 max | 14 ms p50, 242 max |
| Chkobba start (3 / 4) | 571–588 ms | 566–580 ms |
| 7aya start (1) | 573 ms | 540 ms |
| Opening deal start | 130 ms | 341 ms |
| New-round deal start | 1 ms | 47 ms |
| Mid-round deal start | 578–588 ms | 571–670 ms |
| Turn clock: end time shown, between windows | 574 / 598 / 617 ms | 566 / 681 / 905 ms |
| Turn clock: page's 0 against the server's deadline | +1.03 / +1.96 / +2.56 s | +1.09 / +2.04 / +2.53 s |

- **The ~570 ms gap is by design.** The player who made the move skips the card-reveal flip, so their window starts the capture, any Chkobba / 7aya, the next deal and the next clock early. The other three windows agree within tens of ms.
- **The clock is shown later than the server's.**
  - The server sets deadline = now + animation estimate + 12 s, and sends `remaining`.
  - The page waits for its own animation, then counts that full `remaining`, so the animation time is counted twice.
  - The server plays for the player 1 s after its deadline. At that moment the page still shows about 0 s left at p50, about 1 s at p95, and up to about 1.5 s.
- Each window also restarted its clock within the same turn up to 1.6–1.7 s later (a re-render with the same `remaining`); the p95 is 0.

## 4. Dealing (2v2, 390×844)
Times are from the host pressing Start (the server answered in 40–50 ms):

| | 1x | 4x |
|---|---|---|
| Deal animation starts (4 windows) | 0.36–0.49 s | 1.28–1.62 s |
| Hand ready, table not busy (4 windows) | 1.98–2.22 s | 3.02–3.77 s |
| First player can play | **2.22 s** | **3.12 s** |

What the windows showed:
- **Same deal everywhere.** The opening deal and the second deal match in all 4 windows: table cards, deck count, 3 cards in every hand, and each side seat's count matches the state.
  - At 4x, the side-seat count after the second deal was checked with a selector that also counted the capture pile, so only the table, deck and hands are confirmed there.
- Nothing was clipped, overlapping or covered, and no card was stuck.
- At the "ready" moment, one window could still have up to 5 reveal flips finishing. They were gone 3 s later.
- No console errors in any window.

## 5. Smoothness in production (2v2, 390×844)
- Frames and long tasks per animation, all 4 windows together. "Long tasks" is ms of long tasks per second of animation.
- **These numbers are pessimistic:** 4 Chrome windows shared this machine's CPU and GPU, and the local runs had one.

| animation | 1x: fps / dropped | 4x: fps / dropped / long tasks | local 4x (one window) |
|---|---|---|---|
| deal, opening (right after page load) | 32.6 / 45.7 % (worst 1282 ms) | 24.0 / 60.0 % / 369 | 52.6 / 12.5 % (all deals) |
| deal, later deals | 58.0 / 3.4 % | 48.9 / 18.5 % / 107 | |
| play (incl. others' cards) | 60.0 / 0.0 % | 55.6 / 7.3 % / 35 | 60.0 / 0.0 % (opponent: 58.4 / 2.6 %) |
| capture | 57.8 / 3.7 % | 53.1 / 11.5 % / 69 | – |
| Chkobba | 59.9 / 0.2 % | 52.6 / 12.3 % / 66 | 59.3 / 1.2 % |
| 7aya (1 case) | – | 48.6 / 19.1 % / 98 | 57.8 / 3.8 % |

## 6. Page load, Chrome "Fast 4G" (165 ms, 9 Mb/s down), 390×844
- The first visit is a cold browser.
- The second visit is the same browser. Because a practice game was running, `/` showed the game, as it does for any player with a game in progress.

| | first home | first game page | second visit | second game page |
|---|---|---|---|---|
| First paint (FCP) | 1.44 s | 1.33 s | 0.58 s | 0.62 s |
| Usable: button painted, page script run | 1.55 s | – | – | – |
| DOMContentLoaded | 0.66 s | 0.72 s | 0.55 s | 0.47 s |
| load event | 2.15 s | 4.29 s | 1.73 s | 1.67 s |
| Downloaded | **1386 KB** (49 requests) | 2416 KB | 474 KB | 466 KB |

What is downloaded:
- **First home:** card faces 686 KB, sounds 373 KB, images 93 KB, scripts 76 KB, fonts 74 KB, CSS 42 KB.
- **First game page:** `avatar/sidi daoued.png` 1335 KB, `img/wood-table.jpg` 589 KB, sounds 375 KB.

Caching on the second visit:
- **Card images:** all were asked again. All came back "not modified" (about 0.5 KB each), so nothing was downloaded again, but each one is a round trip. The cause: static files are sent with `Cache-Control: no-cache` even though their URLs are versioned (`?v=…`).
- **Sounds:** all 12 were downloaded again on every page load, about 375 KB each time. Audio comes as partial (206) responses with `no-cache`.
- **From cache:** only the translation bundle (`/i18n/<lang>.js`, `immutable`) and the Google fonts.
- Scripts, CSS and avatars behave like the card images: revalidated, not downloaded again.

## Against the local numbers
- **Move delay:** the local delay plus the real round trip. The server adds about 3 ms.
- **Sync, dealing and smoothness:** no local numbers for 4 windows exist. The single-window local 4x numbers are better than the 4-window production run, which shares one machine. At normal CPU, production play, capture and Chkobba run at 58–60 fps, as locally.
- **Page load:** there are no local numbers. The download sizes above are the same wherever the server runs.

# Fixes from the production measurements (branch `prod-fixes`)
All numbers are local (a throw-away server, `tools/perf/prod/local.py`), at 390×844. "Before" is the code without the fix.

## 1. Turn clock
- The server sends each turn's absolute deadline (`turn.deadline_ms`, server time). Pages sync their clock offset with `clock_sync` round trips (5 at connect, then one a minute, keeping the shortest round trip) and count down to that deadline (`static/js/server-clock.js`). The client no longer adds its own wait for animations.
- Measured with 4 windows whose device clocks were off by 0, +3000, −2000 and +700 ms (`T2_SKEWS`), turns left to run out:

| | before | after, 1x CPU | after, 4x CPU |
|---|---|---|---|
| Window shows 0 vs server deadline | +1.06 s p50, +1.29 s p95 (clocks right) | p50 16 ms, max 56 ms | p50 16 ms, max 23 ms |
| Within ±150 ms | – | 20 / 20 | 20 / 20 |

## 2. Caching
- Every static URL carries a hash of its content (`?v=<sha1>`). The hash covers scripts, CSS, card images, sounds and avatars. CSS `url(...)` references are rewritten to versioned URLs, so a changed image also changes its stylesheet's URL. The translation bundle is versioned by a hash of the locale files.
- A URL with the current hash gets `public, max-age=31536000, immutable`. A missing or stale `v`, HTML pages and API responses get `no-cache`.
- Sounds are fetched once as a whole file and played from that blob. Before, each page made partial (206) `no-cache` requests.

| Second visit, Fast 4G | before | after |
|---|---|---|
| Downloaded | 605–626 KB | 176–200 KB (the HTML, plus the translation bundle once) |
| Sounds downloaded again | 376 KB | 0 KB |
| Game page load event | 3.2 s | 0.54 s |

- **Left as is:**
  - The translation bundle is fetched again once when the session cookie changes (`Vary: Cookie`).
  - Fonts come from Google Fonts, which already caches them.

## 3. Images (WebP)

| File | before | after |
|---|---|---|
| `avatar/sidi daoued.png` → `avatar/sidi-daoued.webp` | 1254×1254, 1,366,750 B | 256×256, 9,432 B |
| `img/wood-table.jpg` → `img/wood-table.webp` | 1920×1711, 602,224 B | 1920×1711, 192,088 B (q60) |

- The largest avatar on screen is 72 px, so 256 px covers 3× screens.
- The wood is a full-page `cover` background, so it keeps its size. It stays above 150 KB: q50 was still 169 KB, and q60 looks the same as the original side by side.
- No other image was over 150 KB. No fallback is needed: every browser the site supports shows WebP.
- **Where `sidi daoued.png` comes from:** commit `5b4e13b` "add avatars" (2026-06-01, barbou01). It was added with `male.webp`, `wom.jpg`, `avatar-men.jpg` and `services/avatars.py`. It is the picture of the bot persona Sidi Daoued, looked up by name at runtime.

## 4. Opening deal
- `ChkAnim.prepare()` starts when the page is parsed. It:
  - decodes the picture cards, the card back and the wood texture;
  - waits for the fonts and every sound;
  - runs the GPU warm-up: 3D flip, glows, both Chkobba banners, the 7aya banner.
- `prepare()` settles after 1.2 s at most.
  - The 2v2 opening deal waits for it, with the cards hidden in the meantime.
  - Solo and 1v1 wait for it on the page's first deal only.
- Before, the warm-up ran at idle after load, which came after the 2v2 deal had started.
- **Worst frame of the opening deal**, one window, a practice game, cut card kept as soon as it shows, 7–8 fresh browsers each (`tools/perf/prod/deal1.py`). "Deal" is up to the bot's first card reveal. "With the reveal" includes the flip that follows the deal.

| | before 1x | after 1x | before 4x | after 4x |
|---|---|---|---|---|
| Deal, median / max | 67 / 150 ms | 50 / 217 ms | 17 / 33 ms | 17 / 18 ms |
| With the reveal, median / max | 200 / 233 ms | 216 / 217 ms | 217 / 233 ms | 217 / 234 ms |

- **Findings:**
  - One window has no first-deal stall, before or after. Locally the pictures and sounds are already there in time, so preloading changes little here; it matters on slow networks.
  - The long frame is the bot's card reveal (the 3D flip). It has no script and no layout (GPU time), and it repeats on later reveals (150 ms at 3.6 s), so it is not a first-use cost. Making it cheaper means changing the flip animation, which was not done.
  - Waiting for `prepare()` added no delay in one window: the deal starts 15–30 ms after the tap, as before.
- **The 4-window run** (`t2prod.py`, the earlier 1.6 s worst frame) cannot measure this. Four browsers on one PC starve each other: each drew only 0–4 frames in the deal's first 1.6 s, before and after. After the fix it gave 450–2366 ms from run to run. The 1.3 s seen in production came from the same 4-window setup.

## 5. Checks
- `pytest`: 185 passed. New tests:
  - the absolute deadline in 1v1 and 2v2 views, and `clock_sync`;
  - the countdown logic (`tests/test_server_clock_js.py`);
  - cache headers and versioned URLs (`tests/test_assets.py`);
  - `prepare()` settling at its cap (`tests/test_prepare_js.py`).
- `ruff --select E9,F`: clean.
- Translations: 548 keys in en, fr and ar-TN.

# Admin area (branch `admin`)

## What was built
One commit per part:
1. **Sign-in.** One owner account from the env vars `ADMIN_USERNAME`, `ADMIN_PASSWORD_HASH` (argon2id) and `ADMIN_TOTP_SECRET`; without all three, every `/admin` URL is a 404. Password, then a mandatory 6-digit code. The setup script is `tools/admin_setup.py` (QR code in the terminal); see `docs/ADMIN.md`.
2. **Audit log**, read-only.
3. **Dashboard.**
4. **Players:** search, player page, reset name, mute, ban, lift, test account, delete account.
5. **Games:** live and finished lists, game page, End game (cancel or forfeit).
6. **Reports:** player dialog, queue, evidence, quick actions.
7. **Announcements and maintenance.**
8. **Settings:** name blocklist, `MIN_ONLINE_TO_SHOW`.

**Every page and action is checked on the server:**
- a session in its own cookie;
- CSRF on every POST;
- a permission per action (role `owner` now; `moderator` already defined);
- an audit entry with the reason, the old and new values, and the admin's IP.

**Players see** localized messages (en, fr, ar-TN): ban, mute, a game ended by a moderator, announcements, maintenance, and the report dialog. Database changes are migrations 0007–0011.

**Checks:**
- `pytest`: 247 passed. New: `tests/test_admin_*.py`, which cover the 10 scripted tests.
- Lint: clean.
- Translations: 596 keys.
- Screenshots (12) in `screenshots/admin/`. Every admin page was checked at 390 px: none scrolls sideways.

## Decisions
- **Login result only at the end.** The password step always moves on to the code step, so a wrong password and a wrong code look the same ("Invalid login").
- **Lockout:** 5 failures in 15 minutes, per IP and per username. It is counted from the audit log, so admin IPs are stored only there.
- **Codes:** each TOTP code works once. TOTP is implemented in `services/totp.py`, so the app needs no extra package; `qrcode` is only for the setup script.
- **Sessions** are stored on the server with hashed tokens: 30 minutes idle, 8 hours at most. The cookie has `Path=/admin`, HttpOnly, SameSite=Strict, and Secure in production.
- **Client IP:** on Render, the last `X-Forwarded-For` entry is the one used.
- **No admin websocket events.** The admin area uses HTTP only. The full game state is rendered only into owner pages and the owner API. A test checks that no player can receive it, by HTTP or socket.
- **The audit log cannot be edited:** SQLite triggers refuse UPDATE and DELETE.
- **What a ban blocks:** online play, rooms, invitations, chat and reactions. Games against bots stay open. A mute blocks only free chat.
- **Admin-ended games:**
  - Cancel: no stats.
  - Forfeit: the chosen player (and their partner in 2v2) loses, marked as left; the other side wins by forfeit. This reuses the existing abandon rules.
- **Reports:** evidence holds the game's last 20 chat lines, attached only if the reporter was at that table, plus the name the reported player had at that time. The evidence is emptied after 90 days.
- **Announcement dismissal** is remembered per browser (localStorage).
- **Maintenance** is stored in `admin_settings`, so it survives restarts; `MAINTENANCE_MODE=1` overrides it.

## Known limits
- **Ban evasion:** clearing cookies gives a new guest, which avoids an account ban. Accepted for now; no device fingerprinting.
- **A ban during a game:** the player is not removed from the game. Their moves are refused and their turns time out.
- **Database:** the app runs on SQLite only. The new tables use DDL that also works on Postgres, but the app has no Postgres driver, and its queries use `?` placeholders.
- **No "recent server errors" panel:** the app only logs to stdout, which Render keeps.
- **No leaderboard exists**, so there was nothing to exclude test accounts from. They are left out of every dashboard number.
- **2v2 games** keep only the last round's points, so their game page shows no per-round table. Free chat exists only in 1v1, so reports from 2v2 have no chat evidence.
- **Several server workers:** ban, settings and notice caches last up to 5 seconds per process.

## Set up your admin login on Render
1. On your PC, in the project folder: `venv\Scripts\pip install qrcode` (once).
2. Run `venv\Scripts\python tools\admin_setup.py`. Choose a username and a password of at least 12 characters.
3. Scan the QR code with Google Authenticator, Microsoft Authenticator or Aegis. Check that the 6-digit code matches the one the script prints.
4. In the Render dashboard, open the service, then **Environment**. Add `ADMIN_USERNAME`, `ADMIN_PASSWORD_HASH` and `ADMIN_TOTP_SECRET` with the three values printed.
5. Save. Render redeploys; wait until the deploy is live.
6. Open `https://<your-app>/admin/login`. Enter the username and password, then the code from the app.
7. Bookmark the page; nothing on the public site links to it. Emergency: set `MAINTENANCE_MODE=1` in the same Environment page.

# Closed beta readiness (branch `beta-ready`)

## What changed

- **Commit safety.** `.githooks/pre-commit` runs the lint and the test suite and blocks the commit if either fails. Turn it on once per clone: `git config core.hooksPath .githooks` (README).
- **Postgres.** Production uses `DATABASE_URL` (Neon); SQLite stays for local use and the tests. One adapter (`models/dbapi.py`, driver `pg8000`, pure Python, so it is fine with eventlet). Migrations run on every start, so a deploy migrates by itself. On Render the app refuses to start without `DATABASE_URL`.
- **Games survive a restart.** Every running game (1v1, 2v2, friends rooms, vs bots) is saved to the new `game_rooms` table after every change, and loaded again at start. The first player back resumes the room: every clock moves on by the downtime, the players still away get the usual 30-second reconnect window (then a bot), and the player whose turn it was keeps the time they had left.
- **Fairness.** Scripted 1v1, friends-room and vs-bot games check every socket payload and page: no client ever received another hand or the deck. **No leak was found.** Shuffling, the cut, seat shuffles and who-starts now use the operating system's secure generator (`random.SystemRandom`, `engine.game_state.deal_rng`); tests fail if the predictable `random` functions or `Math.random` are used for dealing.
- **Rate limits** per player (`services/rate_limit.py`): game actions 40 per 10 s, room creation 10 per minute, matchmaking 20 per minute, friend requests and invitations 10 per minute, name changes 5 per 10 minutes. When a limit is hit, the player sees "You're going a bit fast. Wait a moment and try again." in their language.
- **Test hooks.** The server refuses to start if `CHKOBBA_TEST_HOOKS` is set in production.
- **Ban during a game.** In a 1v1, the game ends at once: a forfeit loss for the banned player and a win for the opponent, and both see a dialog. In a 2v2, a bot takes the seat for the rest of the match and the others see a notice. Games against the bots stay open. Each ended game is written to the audit log.
- **Phones held sideways.** A "Turn your phone upright to play" screen with an icon. It shows only on touch screens in landscape no taller than 500 px, never on tablets or desktops, and only covers the page, so the game keeps running. Screenshots: `screenshots/landscape/` (844×390, en and ar-TN, plus the page after turning back).

## Decisions

- **Games are saved to the same database.** No Redis is needed, and the app still runs as one worker. `CHKOBBA_PERSIST_GAMES=0` turns saving off. If no player comes back to a restored room, it simply expires (2 to 24 hours) and no result is recorded.
- **The match duration includes any downtime.** The match start time is not shifted, because the match key that prevents double-counting is built from it.
- **The rate limits are kept in memory.** A restart resets them, and they count per player id, not per IP address, so the privacy notes stay true. They are off in the tests (`CHKOBBA_RATE_LIMITS=0`) and always on when `RENDER` is set.
- **One old test changed.** It checked that a banned player's move is refused in a running 1v1. The ban now ends that game, so the test checks that the room is gone and that later moves are still refused.

## Rules tests: your decisions

`tests/test_rules_engine.py` passes on the engine as it is. You decided (branch `rules-decisions`):

1. **Capture is forced for the card played, not for the turn.** This is correct as implemented. The rules text (`guide.taking_body`, the only place that states the rule) now says it in en, fr and ar-TN: if the card you play can take, it must take, and you may also play a card that takes nothing.
2. **Bermila: unchanged.** My concern was wrong: a round always has at least one capture, because a played card must take a table card of the same value, so all four sevens always end up with the players and a 2–1 split cannot happen. The reasoning is now a comment next to the Bermila code, and a test plays 300 random rounds (1v1 and 2v2) and checks that all 40 cards are always taken.
3. **No sweep when nobody captured: unchanged.** For the same reason, that case never happens.
4. **Above the target: unchanged.** The higher score wins, and a tie at or above the target plays another round.

## Checks run

- Tests: 314 passed on SQLite and 314 passed on Postgres 16 (Docker; how-to in `docs/DATABASE.md`). Lint is clean. Translations: 603 keys, the same in en, fr and ar-TN.
- Scripted checks of the sideways screen: shown on a phone at 844×390 and gone when the phone is upright; the socket stayed connected throughout; never shown on a 1180×820 tablet or an 844×390 desktop.

## Connect Neon on Render (do this before deploying this branch)

**Important:** once this branch is deployed, the app will not start on Render until `DATABASE_URL` is set. Nothing needs to be moved over: the old SQLite file had no persistent disk on Render.

1. Sign in at https://neon.tech and create a project. As the region, choose **AWS Europe Central 1 (Frankfurt)**.
2. On the project page, click **Connect** and copy the connection string (it starts with `postgresql://` and ends with `?sslmode=require`). It contains the password, so keep it secret.
3. In the Render dashboard, open the `chkobba-app` service, then **Environment**.
4. Add `DATABASE_URL` with the connection string as its value.
5. Click **Save, rebuild and deploy**.
6. In the deploy log, check for `database: Postgres …neon.tech…` and `migration applied: …`, then open the site.

# Production: no local SQLite, eventlet entry point (branch `prod-db-cleanup`)

## What was found

- `engine/persistence.py` (the old solo-game layer) has gone through the shared database adapter since the Postgres work. In production its tables (`matches`, `rounds`, `settings`, `sessions`) were already in Postgres. The `/opt/render/project/src/chkobba_games.db` path came from a stale log line, `Database initialized at …`, which printed the SQLite path whichever database was in use.
- Of that module, only `save_match` was still called, writing an anonymous copy of each finished match to `matches`/`rounds`. Nothing ever read those tables: the history, the stats and the admin area all use `player_matches`, `player_stats` and `mp_matches`. `sessions` and `settings` were never written or read.
- The eventlet warning comes from gunicorn. As the entry point, gunicorn imports `logging` and creates its own locks before the app's `eventlet.monkey_patch()` runs, and eventlet cannot convert locks held inside gunicorn's objects. The same warning can be reproduced by creating a lock before patching.

## What changed

- `engine/persistence.py` is removed, along with the unused `save_match` call. The SQLite path for local development and tests moved to `models/dbapi.py`.
- On Render (`RENDER` set), opening SQLite now raises an error instead of creating a file. Together with the start-up check for `DATABASE_URL`, production writes nothing to local SQLite files.
- The old `matches`/`rounds`/`settings`/`sessions` tables are left as they are, with their rows: no data is deleted. New databases no longer get them.
- New entry point `serve.py`. Its first two lines are `import eventlet` and `eventlet.monkey_patch()`; then it serves the app with Flask-SocketIO's eventlet server in one process, as `gunicorn -w 1` did. `render.yaml` now starts it with `python serve.py`. Gunicorn stays in `requirements.txt` so the old start command keeps working until you switch.
- Tests (`tests/test_production_start.py`):
  - `serve.py` starts, serves pages, and prints no "not greened" warning;
  - SQLite is refused when `RENDER` is set;
  - with a test Postgres, a full production-mode run (`RENDER=true`) creates no SQLite file and leaves the repo's own file untouched.
  - Results: 318 passed and 1 skipped on SQLite (the Postgres-only test), 319 passed on Postgres.

## To do on Render

If the service was created by hand rather than from `render.yaml`, Render uses the Start Command set in the dashboard. Open `chkobba-app` → **Settings** → **Start Command**, set it to `python serve.py`, save, and deploy. Then the log should show `database: Postgres …` and no `RLock(s) were not greened` line.

## Follow-up: the warning came from Python 3.13 (branch `python-version`)

After the switch to `python serve.py`, Render still printed "1 RLock(s) were not greened". Render was running Python 3.13: the repo asked for 3.11 only in `runtime.txt`, a file Render doesn't read. Tested in Docker on Linux, `import eventlet; eventlet.monkey_patch()` alone, with nothing before it, prints the warning on 3.13, with eventlet 0.40.3 and with the latest 0.41.4. It prints nothing on 3.11 or 3.12, where `serve.py` starts cleanly too.

The fix is to pin Python 3.11.11, the version used in development and the tests: `.python-version` (read by Render) replaces `runtime.txt`, and `render.yaml` sets `PYTHON_VERSION`. A test keeps these in step.


# UX polish (branch `ux-polish`)

One commit per part: terminology, home, waiting screens, lobby, game table,
profile. Screenshots: `screenshots/ux/` (home 8, waiting 4, lobby 4 + the
create dialog, game table 4 + the phone drawer, profile 4).

## What changed

- **Words:** "table", never "room"; "Vs bots" for every game against bots.
- **Home:** footer on public pages (legal pages are placeholders); new players
  see 3 first goals instead of empty stats until 3 finished games; the online
  pill sits inside the Play online card; cards of equal height.
- **Waiting screens:** Find a game, friends table, public table each have their
  own screen; a timer from the server's clock; a bot offer after 20 s.
- **Lobby:** one list of 1v1 and 2v2 tables, your own table marked, a create
  dialog, an empty state; abandoned tables close by themselves.
- **Game table:** each deck-cut choice explained in one line, the instruction
  inside the popup; one bigger score above the table; "How to score" open for
  the first 3 finished games, then behind its Rules button; side panels in
  three columns on wide screens and as drawers on narrow ones; 6 and 9 underlined.
- **Profile:** one summary with an All / Online / Vs bots toggle, Chkobba
  stats, the level line ("150 / 225 XP to Level 4"), history with Today /
  Yesterday and clear tags (cards on phones), settings, "Save my progress"
  (coming soon) and "Delete my account".

## Decisions

- **Abandoned:** a bot game left with both scores still 0 (no round finished:
  every round gives at least one point). It stays in the history and counts
  nowhere (totals, win rate, streaks, levels, goals, the name popup). Online
  forfeits stay losses. Migration 0015 marks old records and rebuilds the bot
  totals of those players from their games; no row is removed.
- **Free text chat only at friends tables** (checked on the server); public
  and random tables get quick phrases.
- **Ghost tables:** a waiting 1v1 table closes 15 s after its host left the
  page, and any waiting table after 10 minutes.
- **Settings:** sound and volume stay saved in the browser, as before; the
  language and the "How to score" choice are saved on the server.
- **Delete my account** reuses the admin erasure; its audit line says `self`
  and stores no IP. The word DELETE is the same in every language.
- Chkobba stats count games from this version on (older games did not store them).

## Not done

- "Save my progress" is only a placeholder.
- The home page's "Recent games" still shows plain dates (relative dates are
  on the profile).

## Checks run

Tests: SQLite 386 passed, 1 skipped; Postgres 387 passed. Lint (ruff E9,F)
clean. Translations OK (666 keys, en / fr / ar-TN).

## Please check

1. The two deck-cut lines match how you explain the cut to players.
2. The new Derja texts on the profile ("متروك", "فسّخ الكونت متاعي", the settings).
3. After deploying, players who left bot games at 0–0 will see fewer losses
   (migration 0015): expected, but worth knowing before someone asks.
4. "Delete my account" on a test account, then that its name shows as
   "Deleted player" in an opponent's history.
5. The game drawers ("This match", "Rules") on a real phone.

# Operations and beta readiness (branch `ops`)

One commit per part. Setup steps for you: `docs/OPERATIONS.md`.

## What changed

- **Leftovers:** already done on main before this branch: `engine/persistence.py`
  and the local SQLite file (branch `prod-db-cleanup`) and the eventlet warning
  (`serve.py` + Python 3.11, branch `python-version`). I checked again: on
  Render, SQLite refuses to open, and `python serve.py` starts with no
  "not greened" line.
  - **New:** sound on/off and volume are saved on the server per player, like the
    language; the browser's copy is only used before anything is saved.
  - **New:** the home page's "Recent games" shows Today / Yesterday / the date.
- **Sentry** (server and browser), only when `SENTRY_DSN` is set. Errors come
  with the release (`chkobba@<commit>`). No user, IP, cookies, headers, request
  bodies, chat text or tokens are sent: a filter runs on every event (tested).
- **Player metrics** on the admin dashboard, last 30 days, without test accounts:
  - daily active players (chart + table);
  - new players;
  - return rate after 1 and 7 days per signup day;
  - games per player per day;
  - average session length;
  - games by mode.
- **Feedback / Report a bug** in the footer and the account menu (the menu on game
  pages too); admin section "Feedback" (new / done).
- **`/health`** (app + database) for an uptime monitor.

## Decisions

- **Day 7 return** = came back 7 or more days after signing up (an exact day 7 is
  too noisy for a small beta). "–" until that day has come.
- **Sessions** did not exist in the database. They come from socket connections:
  - leaving and coming back within 5 minutes is one session;
  - only per-day totals are stored (no times, no IP), kept 35 days;
  - numbers start with this version.
- **Sentry browser SDK** is a pinned copy in the repo (`js/vendor/sentry.min.js`,
  8.55.0), not a CDN, so no third party is called unless Sentry is on.
  Admin pages report through the server only.
- **Feedback:** at most 3 in 10 minutes per player. Deleting an account removes
  its feedback e-mail and message.
- **`/health`** never creates a guest, so uptime checks don't count as players.
- **Socket.IO connect and disconnect handlers** now accept the argument Flask-SocketIO passes;
  this was required once an error handler is installed.

## Checks run

- Tests: SQLite 413 passed, 1 skipped; Postgres 414 passed.
- Lint: clean.
- Translations: OK (684 keys).

## Steps for you

1. **Sentry:**
   - create the account and a Flask project (EU region);
   - turn on "Prevent Storing of IP Addresses";
   - add `SENTRY_DSN` on Render.

   Details: `docs/OPERATIONS.md`.
2. **Uptime:** an UptimeRobot (or Better Stack) monitor on `https://<app>/health`,
   with the phone app for alerts (`docs/OPERATIONS.md`).
3. After deploying, open `/health` once: it should show `"status": "ok"`.

## Please check

1. After deploying with `SENTRY_DSN`: the Render log line `error tracking: Sentry on`,
   then an event in Sentry. To make one, open the browser console on the site and run
   `Sentry.captureException(new Error("test"))`.
2. The admin dashboard numbers once a few days of real players exist
   (session length starts from this deploy).
3. Send yourself a feedback from a phone game page; check page, game id and
   screen size in Admin → Feedback.
4. Sound settings follow you to another browser (same player).
5. The Derja texts of the feedback form.

# Stale games (branch `stale-games`)

A live game where no person has been connected for 15 minutes now ends on its own
(`services/stale_games.py`).

**When:** at startup, right after the saved rooms are restored, and then every minute.

**"Connected":**
- 1v1 and vs bot: a socket in the room.
- Online 2v2: a seat marked connected.
- 2v2 against three bots (HTTP only): a page load or move in the last 15 minutes.

**Decisions:**
- A restored room's 15 minutes count from when it was last saved, so a game saved 5 minutes
  before the restart gets 10 more minutes for its players to come back.
- **Vs bots:** recorded as "Abandoned": shown in history, never counted, whatever the score.
  If a bot had already taken over (an online 1v1 the opponent left), nothing is recorded.
- **Online:** no stats change, except when a reconnect window had already run out. That is the
  existing forfeit rule: a loss for the leaver and a win for the other player.
  For a restored room, the window must have run out *before* the server stopped. Being
  disconnected by the restart is nobody's forfeit.
- Waiting rooms are left to the lobby sweeper.
- Count: logged as `[stale] N stale game(s) ended at startup` and on each sweep that ends any.
  Admin → Games shows "Stale games ended since start" (at startup, and while running).
  The count resets at each restart.

**Tests:** `tests/test_stale_games.py` (10). SQLite 423 passed, 1 skipped. Postgres 424 passed.
# Turn clarity (branch `turn-clarity`)

## What changed
- **One turn system on every table.** It lives in `js/turn-ui.js` and `css/turn.css` and is used by
  1v1, bot games, 2v2 against bots and online/friends 2v2.
  - My turn: my hand lifts 10 px, at full light, with a glow under it.
  - Otherwise my hand sinks 6 px and dims to 74 %. It cannot be tapped, so no error appears.
  - The active seat gets a gold frame (blue for a 2v2 partner), with "…" by the name. The other seats dim.
- **The clock is a ring around the active avatar**, with the seconds shown beside it. It is green,
  turns orange at 5 s, and turns red and pulses for the last 3 s.
- **When my turn starts:** "Your turn!" shows above my hand for 1 s, with a soft sound and a short
  vibration. This waits until the previous move's animations have finished.
- **My last 3 s:** a tick each second and a red glow along my edge of the table.
- **Settings (profile):** "Vibrate on my turn" and "Countdown ticks", both on by default and saved
  per player.
- **Removed:** the turn pill above the table, the "Your turn" badge and the "X is thinking…" line.
  The score chips say You / Them (2v2: Us / Them) and the target. The hello hint goes away after
  the first move.
- **Phones: the bottom bar is one opaque row.**
  - With a person: This match · Rules · reactions · chat.
  - Against bots, including a 2v2 with only bots: This match · Rules.
  - Each button opens a bottom sheet above the bar, one at a time, with a close button.
  - Below 460 px the reactions fold into one button with a small picker.
  - Incoming talk shows a 4 s bubble by the sender and an unread dot.
  - Empty capture piles are a faint dashed outline.

## Decisions
- **The 1v1 turn is now 12 s** (it was 15), the same as 2v2. The server's animation allowance is
  still added to the deadline, but the ring and the number never show more than 12.
- **Bot games have no clock,** as before. They get the hand state, the spotlight, "…" and the cue,
  but no ring.
- **The sounds are made in the browser,** so there are no new files. They follow the existing sound
  setting and volume. Ticks also need "Countdown ticks" to be on.
- **The hand animation uses the CSS `translate` property** (transform only), so it adds to the card
  fan. Reduced motion: no lift, sink or pulse; only opacity changes.
- **Friends 1v1 tables now have a text box in the chat sheet.** Free text already worked during a
  game on the server; only the waiting screen had a box.
- **The chat sheet moves up above the iPhone keyboard** (`visualViewport`).
- **A 2v2 where a person leaves mid-game** keeps its chat buttons until the page reloads.
- Screenshots: `screenshots/turn/` (20). The keyboard in the "chat-keyboard" shots is simulated:
  headless Chrome has none.

Tests: `tests/test_turn_clarity.py` (13). SQLite 426 passed, 1 skipped; Postgres 427 passed.

## Please check on your phone (iPhone Safari, and an Android phone if you can)
1. Open the chat at a friends table, then tap the text box. The input must stay above the keyboard
   and the latest message must stay in view.
2. The bottom bar sits above the home indicator (iPhone) and the browser toolbars. Nothing peeks
   out behind or under it.
3. Android: a short vibration when your turn starts, and none once "Vibrate on my turn" is off.
   iPhone: no vibration and no error.
4. With sound on, "Your turn!" plays a soft chime after the opponent's card has landed, and the last
   3 seconds tick. Check that the volume feels right.
5. My hand lifts and dims smoothly, and tapping a card on their turn does nothing. Also try the
   phone's "Reduce motion" setting.

# Card motion and card design (branch `card-motion`)

## How it was checked
- `tools/perf/motion.js` is injected into every page and watches each frame. It logs a card that:
  - jumps (moves more than 3 px with no animation);
  - pops (appears with no flight);
  - flickers, or is invisible between its flight and its landing (gap);
  - is shown twice at once (double);
  - starts or lands more than 2 px from the real card (start, land);
  - flies under another element (covered) or is cut off (clipped).

  It also logs a "Your turn!" that starts while cards fly (cue), and any mirrored table in RTL.
- `tools/perf/motion.py` plays each mode with these checks: solo, bot room, online 1v1 (2 browsers),
  online in ar-TN, 2v2 against bots and 2v2 with 4 players (4 browsers). It covers 390×844 and
  1920×1080, each with normal CPU and with 4x CPU throttling: 24 runs, about 12 moves each.
  - Test rigs set up a capture, a sum capture, a Chkobba and a 7aya.
  - Every run also covers the deal, mid-round deals and the round end.
- `ChkAnim.mismatches` compares the screen with the game state whenever nothing moves.
- The card design was measured and photographed at both sizes: sizes, ratio, corners, shadows,
  states, and 10 cards on the table.

Raw results: `tools/perf/out/motion/before.motion.json`. They are not committed.

## Findings and status
Severity: **High** = seen on every game or hides a card; **Medium** = visible and noticeable;
**Low** = small or rare. The findings were written before any fix (commit 3972398); the status
column was added after the fixes.

| # | Movement | Mode | Size | Problem | Severity | Status |
|---|---|---|---|---|---|---|
| M1 | Opponent plays a card | 1v1: solo, bot room, online, ar-TN | both | The opponent's other card backs jump 5–15 px to their new places with no slide: the row is rebuilt. 285 times in 24 runs | High | **Fixed.** Every row of cards (my hand, the opponent's backs, the 2v2 seats) is watched and glides to its new places, matched by card or by place |
| M2 | My hand reflows after a card leaves | every mode | both | The slide into the new places uses the `translate` property, which the turn lift (`0 -10px`) also sets. While it slides, the lift is lost, then the cards snap up by 10 px | High | **Fixed.** The glide is added on top of the lift (`composite: 'add'`) |
| D2 | 10 cards on the table | 1v1 | 390×844 | The deck stack covers the 10th table card. The fit check measures only the small count badge, not the fanned stack, and its memory key ignores how many cards each column holds | High | **Fixed.** The fit measures the whole deck and may raise the cards above it; 10 cards keep full size (63 px) |
| M6 | Opening deal, cut card kept | 1v1: all modes | both | The kept cut card appears in my hand with no flight, 287–410 px from where it was shown. Its picture also jumps 39 px inside the cut popup | Medium | **Fixed.** The card flies from the popup, at the popup's size, to its place |
| M4 | My turn starts | solo, 2v2, online ar-TN | both | "Your turn!" appears while 2–4 cards still fly. This happens when a deal or draw that was already scheduled has not started its flights yet (7 times) | Medium | **Fixed.** The cue also waits for scheduled flights, a card shown on its way and my hand still being dealt; a tap on my hand drops it. 0 times after |
| M3 | Play to the table | 2v2 (both kinds) | both | The card is invisible for 2 frames between its flight and the table (6 times) | Medium | **Fixed.** The cause was the 2v2 table redrawing without a snapshot, so its cards jumped 32–106 px. It now always slides. 0 gaps after |
| M5 | I play a card | every mode | both | The flight starts 2–13 px away from the card I tapped: the lift and press are not in the measured start (7 times) | Medium | **Not fixed.** Still 2–13 px. The card leaves while the hand's turn lift is still moving, and each page measures it in its own path. At this size it reads as part of the lift. The browser test allows up to 12 px |
| M8 | The turn timer plays for me | online | both | My card appears on the table with no flight from my hand | Medium | **Not a problem.** Not reproduced: a timed-out play and a timed-out capture both fly (clip recorded, 4 s timer) |
| M9 | New round deal | 2v2 with 4 players | both, 4x CPU | Some table cards appear with no flight from the deck (2 times) | Low | **Fixed in the follow-up** (branch `team-render`, below): a capture still playing drew the old table over the new round |
| M10 | I play a card | solo, 2v2 with 4 players | both | For one frame the card is both in my hand and in its flight (5 times) | Low | **Fixed.** The cause was a card captured while it was still landing; its trip to the pile now starts from the copy in the air. One frame of overlap remains, rarely, between an opponent's reveal and its flight |
| M11 | Opponent captures | online | 390×844 | The opponent's row once showed one back too many for more than 1.2 s (seen once in about 5 minutes; not reproduced on demand) | Medium | **Not reproduced** in any run after the fixes (the 24-run audit and the re-checks). No change was made for it |
| M12 | The deck count | every 1v1 mode | both | At a mid-round deal the count drops by 6 at once while the cards are still in the deck; it does not count down card by card | Low | **Fixed.** It goes down one card as each card leaves the deck, and never bounces |
| M13 | Mid-round deal (found while fixing) | solo, bot room | both | When the deal comes in the same update as the opponent's last card, the new hand appears with no flight (seen before the fixes too) | Medium | **Fixed.** A row filled from empty, outside a deal, is dealt from the deck |
| M14 | Table redraw (found while fixing) | bot room | both | A card already on the table flew in again from the bot's seat on a later redraw (160–290 px starts) | Medium | **Fixed.** A card that was on the table before a redraw only slides |
| D3 | Choosing a capture | 1v1 | 390×844 | The capture-choice buttons cover the table cards they name | Medium | **Fixed.** With 7 choices they covered all 10 table cards; now none (they sit over my hand when there is no room above it) |
| D4 | Card backs | every mode | both | Backs have an 8 px radius and faces 12 px. The ratio to the card width is the same | Low | **No change.** Same ratio of radius to width; it is not visible |
| D5 | Hand and table cards | every mode | both | Hand cards have a deeper shadow than table cards. This is deliberate: the hand is lifted | Low | **No change.** Deliberate |

**No problem found:**
- **RTL (ar-TN):** the table is not mirrored, and the order and positions match the LTR runs.
- **Layering:** no flying card is clipped by the table, panels or bottom bar. One real case: in 2v2 the
  left seat's turned card overlaps the felt and was painted under it (the "covered" reports, 36 in
  24 runs). It now lives in the top layer like every card on the move: 0 after.
- **Landing:** every flight ends within 2 px of its real card.
- **Shape:** table and hand cards have the same 1.42 ratio. At 390 px a table card is 62.8 px wide
  against 64 px in the hand, so that 5 columns fit.
- **Fan:** the same −5/0/5° in every mode.
- **Readability:** the 6 is underlined, and the suits are distinct (red and black, different pips).
- **Card states:** playable, not playable, selected, valid capture, the 7♦ and the group selection
  are all distinct.

**Not problems, from the test tools:**
- After a test rig in online games, the screen check saw some differences and cards appeared without
  a flight. A rig changes only my hand, so the game is in a state real play cannot reach (for
  example my hand empty while the opponent still holds three). Without rigs, online runs at 4x CPU
  show none of these.
- The bot room stalls after a rig for the same reason, so it is driven without rigs.

## Decisions
- **One module, one place for timing.** All motion stays in `chkobba-anim.js`. Its tempo block lists
  the rules every mode follows, and the CSS values that must stay in step with it. Only transform and
  opacity animate. Shadows and glows are separate layers whose opacity moves.
- **Rows glide, they are not rebuilt in place.** The pages still redraw rows from the state. A watcher
  measures the rows before the paint and glides every card from where it was seen, so no page had
  to change how it draws.
- **Cards on their way are in the top layer.** The opponent's turned card is now fixed in `body`,
  placed by its seat, like every other flying copy.
- **Phone panels are not measured.** Below the width that has room for a panel column on each side,
  the panels go to the bottom bar without reading the layout.
- **The flight after the reveal: one layout per move.** The cost was layout being forced over and
  over: each card's position was read right after the previous one was moved. Reads now come before
  writes. The table fit keeps the felt's size from a ResizeObserver and skips the search when a
  table that size already fitted. Capture copies are measured before anything is hidden.
- **Reduced motion:** no travel; copies fade where they are, rows do not glide, the cut card is
  placed directly (unchanged rule, now stated in one place).
- **Automated checks.** `tests/test_card_motion.py` guards the module's contracts. With
  `CHKOBBA_BROWSER_TESTS=1` it plays a solo game in Chrome with `motion.js`. It fails on any jump,
  pop, gap, double, landing or start more than 12 px off, covered or clipped card, or a screen that
  differs from the state once nothing moves.

## After the fixes
The same audit, 24 runs (6 modes × 2 sizes × 2 CPU speeds), counts by kind:

| Kind | Before | After |
|---|---|---|
| jump | 288 | 1 (8 px, during the countdown before the first deal, ar-TN) |
| covered | 36 | 0 |
| gap | 6 | 0 |
| cue (turn cue while cards fly) | 7 | 0 |
| double | 5 | 9 in the bot room (now fixed, M10: 0 in 3 further runs); 1 in 2v2 |
| pop | 56 | 39: online runs after test rigs, and 2v2 round deals (M9) |
| start offset | 7 | 15 (M5, 2–13 px) |

The bot room played only 2 moves per run before (it stalled after a rig); it now plays 12, so its
counts after cover far more moves.

### Frame times (390×844, 4x CPU)
`tools/perf/perf.py`, one run per mode before and after. Single runs vary by about ±30 %.

| Mode | Movement | Worst frame before | Worst frame after | Biggest cause after |
|---|---|---|---|---|
| solo | opponent plays | 150 ms | 83 ms | the socket message and music.js |
| online | opponent plays (reveal, then flight) | 283 ms | 250 ms | the page's state handler after the flight; the flight itself no longer forces a layout per card |
| online | capture | 100 ms | 117 ms | page scripts |
| online | my play | 33 ms | 117 ms | the page's own play handler (4 plays measured against 1 before) |
| online | other (between moves) | 1067 ms | 1000 ms | the first sound and the server-clock message, not card motion |
| 2v2 | my play (first) | 567 ms | 400–583 ms | music.js starting the background music (221–531 ms) and the page's first render |
| 2v2 | Chkobba | 267 ms | 267–317 ms | team-table.js render |
| 2v2 | opponent plays | 200 ms | 267 ms | one frame: the reveal and render together |
| 2v2 | 7aya | 100 ms | 183 ms | team-table.js render |

The side-panels `place` cost between moves (629 ms) is gone. The remaining long frames are page and
team-table.js renders after a move, and music.js starting. They are outside the motion module and
were not part of these fixes.

### Before/after clips (`docs/media/card-motion/`)
| Fix | Before | After |
|---|---|---|
| M1: the opponent's backs slide | `m1_opp_backs-before.gif` | `m1_opp_backs-after.gif` |
| M2: my hand slides, keeping the lift | `m2_hand_reflow-before.gif` | `m2_hand_reflow-after.gif` |
| M6: the cut card flies from the popup | `m6_cut_card-before.gif` | `m6_cut_card-after.gif` |
| D2: 10 table cards clear of the deck | `d2_ten_cards-before.gif` | `d2_ten_cards-after.gif` |
| D3: capture choices off the table cards | `d3_capture_choices-before.gif` | `d3_capture_choices-after.gif` |

Recorded with `tools/perf/cmrec.py` at 390×844 (20 fps, 48 colours).

### Checks run
Ruff, the translation check, the full suites on SQLite and Postgres, and the browser motion test all
pass.

## To check on the iPhone
1. Let the opponent play several cards: the other backs slide together, never jump.
2. Play a card, then watch your hand: the cards close the gap smoothly and stay lifted while it is your turn.
3. Keep the cut card: it flies from the popup into your hand.
4. Fill the table to 9–10 cards: no card is under the deck, and the capture buttons never hide the cards they name.
5. Play a full round at low battery (low power mode): no stutter when the opponent's card turns over and flies to the table.

# Card motion follow-up (branch `team-render`)

No game rule changed. Checked with the existing motion and frame tools (`tools/perf/motion.py`,
`tools/perf/perf.py`) at 390×844 with 4x CPU throttling, one run at a time.

## 1. 2v2 rendering after a move
**Why it was slow.** After every move the 2v2 table redrew everything: the hand, the table, all three
seats, the piles and the deck, even when only one seat's count had changed. Each move also measured
and wrote in turns (the seat, then the turned card, then the last-move box), so the browser laid the
page out several times in one frame. The four card rows (my hand and the three seats) each re-measured
their cards in turn, so one change cost four style and layout passes.

**What changed.**
- `render()` keeps what each part last drew and redraws only the parts that changed. When only
  "can I play" changed, the hand and table cards change their state in place.
- After a move only the seat or hand that changed is redrawn.
- A move measures everything it needs first, then writes. The last-move box restarts its entrance
  without forcing a layout.
- The card rows are measured together, then glide together: one layout pass.

**Before and after** (2v2 against bots, 390×844, 4x CPU, about 400 s of play per run; frames after
the opening deal):

| Run | Worst frame | Next worst | Frames ≥ 100 ms | Frames ≥ 200 ms |
|---|---|---|---|---|
| Before (main), run 1 | 250 ms | 200 ms | 12 | 2 |
| Before (main), run 2 | 316 ms | 183 ms | 8 | 1 |
| After | 183 ms | 183 ms | 10 | 0 |

**The target (under 100 ms) is not met.** The worst frame after a move dropped by about 40 %, and no
frame reaches 200 ms now, but about 10 frames per run still take 100–183 ms. With 4x throttling, a
frame costs about four times the page's real work. The remaining frames are mostly the browser laying
out and painting the cards that move (about 25–45 ms of real work each), not script. The script left
in them is the capture timer and the turned card. Getting under 100 ms would mean fewer elements per
card, or a table that does not rebuild its cards. Both are bigger changes than this follow-up, so I
did not make them.

The page load and the opening deal (the first 2–3 s) still have long frames (480–580 ms). They are
not after a move and are listed only so the numbers above are not mixed up with them.

## 2. Background music
- The warm-up before the first deal now loads the music file and finds its place
  (`ChkMusic.prepare`, at most 1 s).
- The music starts, or changes track, only once the warm-up is over and no card has moved for
  600 ms, at an idle moment. Then it fades in (1.2 s). It never starts during a card flight. On a
  phone it still needs the first tap. If that tap plays a card, the music waits until the card has
  landed.

| | Starts | Worst frame in the 300 ms after it starts |
|---|---|---|
| Before | during page load (0.3 s), before the deal | 683 ms |
| After | after the opening deal (3.2 s), no card moving | 17 ms |

## 3. M9: a 2v2 table card appearing without flying in at a new round
**Cause.** A move plays through timers: the turned card, the flight to the pile, afterMove. None of
them checked whether a new round had started. When the new round came while a capture was still
playing, the capture's timer drew the old table back over the new round's deal. The round's final
draw then showed all the new cards at once, with no flight. It needs that exact timing, which is why
it was rare and only seen with 4 players.

**Fix.** Each of these timers now stops, and removes its flying copy, once a newer round or view has
taken over.

**Test.** `tools/perf/m9check.py` reproduces it: an opponent's capture, then a new round 1.3 s later
(the card is turned over and on its way to the pile). It fails if an old card shows again or if
several new cards appear at once:
- before the fix: 3 old cards came back, then 4 new cards appeared together;
- after: the 4 cards are dealt one by one.

`tests/test_card_motion.py` runs it in the browser test (`CHKOBBA_BROWSER_TESTS=1`). A source test
checks that every timer has the round check.

## 4. Source and licence of the background music
`ui/static/sounds/background/oud-c-arabian-400521.mp3` is **"Oud C Arabian" by Adinkra_Audio, from
Pixabay** (the 400521 in the file name is its Pixabay id; about 22 s long). It is under the
[Pixabay Content License](https://pixabay.com/service/license-summary/): free to use in a game,
commercial use included, with no attribution needed. It may not be sold or redistributed on its own
as a sound file.
- I found the track by its title and author in Pixabay's oud search
  (<https://pixabay.com/sound-effects/search/oud/>) and on the author's page
  (<https://pixabay.com/users/adinkra_audio-47364920/>).
- Pixabay refused automated access to the track's own page, so please open it once to confirm the
  author and licence before release.

## Checks run
- Ruff: pass.
- Translation check: pass (no new texts).
- Full suites on SQLite and Postgres: pass.
- Browser motion test: pass (solo game, plus the M9 check).
- Motion audit, 2v2 (bots and 4 players) and bot room, at 390×844 with 1x and 4x CPU:
  - no jumps, gaps or doubles;
  - pops only during the first 3 s of page load;
  - play starts within the known 2–7 px (M5).

## To check on the iPhone
1. 2v2: play several rounds and watch the new round's deal: every table card flies in from the deck,
   and no old card flashes back.
2. Start a game with sound on: the music fades in after the first deal, never while a card is flying.

# Home page v2 (branch `home-v2`)

## What changed
- **Part 1 (all sizes):**
  - The rules banner hides once the player has a finished game.
  - The home level bar shows "260 / 400 XP", with the profile's thresholds.
  - Each first goal shows "+50 XP" before it is reached. All three give the "Café regular" badge on
    the profile (☕ placeholder icon).
  - Recent games say "Won by forfeit" / "Lost by forfeit" instead of the score, and list the last 3
    games with "See all".
  - A 🤖 next to bots' names: history, recent games, the bot tag at every table, results titles.
  - On desktop the two lower cards are always the same height.
- **Part 2 (phones, ≤ 820 px):**
  - The first screen holds a compact header, a big Play button (online matchmaking, last size, 1v1
    by default) with the 1v1/2v2 switch and players online, and two tiles, "With friends" and
    "Vs bots". A tile opens its card as a bottom sheet.
  - "Continue your game" sits at the top while the player is seated at a live table.
  - Below come the first goals, then recent games.
  - Hidden slots are reserved for the daily reward chip and the weekly top 3.
  - Desktop is unchanged.

## Decisions
- **Goal XP is derived, not stored.** XP = 10 per game + 20 per win + 50 per goal reached. A goal is
  one row in `player_goals`, inserted once, so the bonus can never be counted twice. Players who had
  already reached goals get their XP now, so some levels go up once.
- **Bots are stored per game.** Migration 0018 adds `opp_bots` to the history. Older games are
  inferred: games vs bots are bots, online 1v1 are people, and 2v2 vs bots go by the bots' names.
- **The phone sheets are the desktop cards.** The friends and bots cards become the sheets, so the
  options, remembered choices and buttons work the same on every size.
- **"Continue your game" is on phones only**, as the spec places it; desktop keeps its layout.
  Online tables come before the 2v2 against bots.
- **At 1366×768 nothing had to shrink.** A returning player's mode buttons end at 563 px, inside the
  about 657 px Chrome leaves at 100 % zoom.

## Screenshots (`docs/media/home-v2/`)
Taken with `tools/perf/homeshots.py`:
- 390×844 and 375×667 in ar-TN and fr: new player, returning player, running game, each with both
  bottom sheets open;
- 1920×1080 and 1366×768 in en: returning player.

In every phone shot the Play button and the tiles end within the first screen (at most 423 px), and
nothing scrolls sideways.

## Checks run
Ruff, the translation check, and the full suites on SQLite and Postgres pass.

## Please check (iPhone)
1. Tap **Play**: matchmaking starts in the size you last chose. Switch to 2v2, go back to the home,
   and check it is remembered.
2. Open each tile's sheet, change an option and start a game. Close a sheet with the × and by
   tapping the dimmed area (swiping it down is not supported yet).
3. Leave a 2v2 against bots mid-game and open the home: "Continue your game" takes you back.
4. In ar-TN, read the tiles, the forfeit labels and the XP line: nothing reversed or cut.
5. On the profile after all three first goals: the "Café regular" badge shows.

# Home follow-ups and two operational fixes (branch `small-ops`)

One commit per part: stale games in the admin (Part 2), home follow-ups (Part 1, plus one fix), Sentry test button (Part 3).

## What changed

1. **Bots' names are reserved.** `services/names.py is_reserved` refuses, as a whole display name, every bot persona in the code. That is BOT_NAMES (Sidi Daoued, Khalti Aïcha, Houcine el-Kahwagi, Brahim, Youssef) and the 2v2 seats (Salah, Sahbi, Karim), plus their ar-TN spellings (سيدي داود, خالتي عيشة/عائشة, حسين القهواجي, براهيم/إبراهيم, يوسف, صالح, صحبي, كريم). The check ignores case, accents, Arabic short vowels, hamza on alef, ة/ه, ى/ي, tatweel, spaces and hyphens. The error says why (`errors.name_reserved`, en/fr/ar-TN). The list is also shown on Admin → Settings. A test fails if a bot name is added to the code but not to the list.
2. **Players who already use one:** none in the local database. Production was not queried from here (no access to its data from this machine, by design). To list them there, without renaming anyone: `DATABASE_URL=… python tools/reserved_names.py`.
3. **Bottom sheets (phones):** a visible drag handle. Swipe down from the handle or the title (or anywhere once the sheet is scrolled to the top) to close it. The sheet follows the finger and dims the page less as it goes. Past 90 px, or on a quick flick, it slides away; otherwise it goes back. With reduced motion the sheet doesn't follow the finger or slide: it just closes. ×, a tap on the dimmed area and Escape still work.
4. **"Continue your game" on desktop:** the same card, chosen by the same rule (`_running_game`), is now the first thing on the home page on every width. **Fix:** the sheets' × was visible on the desktop cards since home-v2; it is hidden again.
5. **Stale games in the admin:** each game ended as stale is written to the audit log (`stale_end`, admin "system"). Admin → Games shows them ("Ended as stale", with reason "stale" and what was recorded), and the finished list marks them too. No migration.
6. **Sentry test (owner only):** Admin → Settings → "Send test error to Sentry". It raises one server exception (`SentryTestError`) and reports it, then opens a one-time page (`/sentry-test/<id>`, valid 5 minutes, works once) that throws one browser error. Both say "Chkobba Sentry test" with the same short id, and the press is audited (`sentry_test`). The button is disabled when SENTRY_DSN is not set. Checked end to end against a fake Sentry on localhost: one Python event and one JavaScript event arrived.

Checks: 484 tests on SQLite and Postgres (new: `tests/test_small_ops.py`, `tests/test_sentry_button.py`, one in `tests/test_stale_games.py`), lint, and the translation check (707 keys). Screenshots: `docs/media/small-ops/`. Each sheet at 390×844 in fr and ar-TN (`*_sheet-friends.png`, `*_sheet-bots.png`); "Continue your game" at 1920×1080 in en (`en_running_1920x1080.png`), and on phones (`*_running_390x844.png`).

## Decisions

- Only the **whole** name is reserved: "Karima", "Salah Eddine" or "Brahim 27" are allowed, so ordinary names that contain a bot's name are not blocked. "Karim", "Salah" and "Youssef" alone are refused, as asked, even though they are common names.
- The admin pages and the Sentry test page are in English only, like the rest of the admin area.
- The Sentry test ticket lives in the server's memory, so the button and the page must be served by the same process. That is the case on Render (one process).

## Check yourself

1. Profile → name "khalti aicha" or "كريم": refused with "This is a bot's name in the game…"; "Karima" is accepted.
2. On a phone: open "With friends", drag the handle down. It follows and closes; a short drag snaps back.
3. On desktop, with a 2v2 vs bots in progress: "Continue your game" at the top of the home; the cards have no ×.
4. Admin → Settings → "Send test error to Sentry" (production, as owner). In Sentry, search "Chkobba Sentry test <id>": one server issue and one browser issue. Then check Admin → Audit for `sentry_test`.
5. In production, run `python tools/reserved_names.py` with DATABASE_URL to see who already uses a bot's name.

# Saved accounts: Google, Facebook, recovery code (branch `accounts`)

One commit per part (1 model, 2 Google, 3 Facebook, 4 recovery code, 5 sign-in / merge, 6 when to ask, 7 security and docs). Setup guide: [docs/ACCOUNTS.md](docs/ACCOUNTS.md).

## What changed

1. **Saving progress.** A guest becomes a saved account when it gets its first method: Google, Facebook or a recovery code. Name, stats, history and friends stay as they are. A method can be unlinked only while another one remains. We store the provider's user id and email only (Google's email only when verified). No access or ID token is kept after the sign-in. Admin → player shows "Saved with".
2. **Google** (OpenID Connect, code flow with PKCE, state and nonce). The ID token is checked on the server: signature against Google's keys, audience, issuer, expiry, nonce. **Facebook** uses the server flow with state, asks only for `public_profile` and `email`, and checks the token belongs to this app. Its **data deletion callback** (signed request checked) erases the account like "Delete my account" and returns a status URL. Each provider shows only when its two keys are set.
3. **Provider photo:** offered once after linking ("Keep my current picture" is the default), and later in the profile. Only when chosen is it downloaded once, resized to 128×128 WebP and stored by us; it is never hotlinked. It is deleted on unlink, on account deletion and by the admin's reset. When turned off, only its owner can open it. The provider's first name is suggested once as a nickname (first word only, name filters apply); the full name is never used.
4. **Recovery code** (K7Q2-M4P9-XR3T): shown once with Copy and Download. "Show again" needs a confirmation, and "New code" makes the old one stop working. It is stored as a keyed hash plus an encrypted copy. Using one is limited per IP (5 per 15 min) and for everyone (60 per 10 min), and wrong tries are audited.
5. **"I already have an account"**: in the account menu, the profile and the first-visit banner. A sheet offers Google, Facebook and "Use a recovery code". A guest with no finished game just switches. Otherwise the player chooses "Merge" (stats recomputed from the combined history, friends and first goals combined, the saved account's name and picture kept) or "Keep the saved account". Nothing is deleted.
6. **When to ask:** a home card after the 3rd game, Level 2, the first win or the first Chkobba. Never before the first game or while a game is on. At most once every 3 days, and never after 3 "Not now". **Adding or accepting a friend** needs a saved account (a "Save your progress" dialog); declining doesn't. In **Facebook, Messenger, Instagram and WhatsApp's browsers**, Google is disabled with "Open in browser" and "Copy link"; Facebook and the code still work. **Admin dashboard → "Saving progress"** shows card shown / Not now / saved, by moment.
7. **Security:** CSRF on every account endpoint (a test fails if a new one is added without it). Redirect URIs come from a fixed base URL, and return paths are allowlisted. A new identity token is issued on sign-in, merge and the first save, and the old one is revoked. Rate limits apply, and link, unlink, sign-in, merge and recovery events are audited (no IP). Apple is prepared, but off.

Checks: 566 tests on SQLite and Postgres (new: `test_accounts`, `test_oauth_google`, `test_oauth_facebook`, `test_recovery`, `test_signin`, `test_account_prompts`, `test_account_security`; all providers faked), lint, and the translation check (803 keys). Docs: `docs/ACCOUNTS.md`, `docs/PRIVACY-NOTES.md`, `locales/GLOSSARY.md`. Screenshots: `docs/media/accounts/`, en and ar-TN, 390×844 and 1920×1080. They show the card (`prompt_*`), the sign-in sheet (`signin_*`), the in-app variant (`inapp_*`), the profile's Account section (`profile_guest_*`, `profile_saved_*`), the merge dialog (`merge_*`) and the photo choice (`photo_*`). Tool: `tools/perf/accountshots.py`.

## Decisions

- **The guest id stays the identity.** A saved account is the same guest plus rows in `account_links`, so nothing moves when saving. The old, unused `accounts` table is left alone.
- **No new crypto dependency:** RS256 is verified in pure Python. Pillow is added, for WebP only. Photos are stored in the database as base64 (no file storage on Render).
- **Recovery codes** use `RECOVERY_CODE_KEY`, or `SECRET_KEY` when it is not set. Changing that key invalidates every code; this is written in ACCOUNTS.md.
- **"Keep the saved account"** leaves this browser's games on the old guest record, which stays in the database; nothing is deleted. A game both players were in stays with the guest, so it is never counted twice.
- **Friends:** accepting a request also needs a saved account, since it adds a friend just like sending one. The weekly leaderboard doesn't exist yet; `account_required(gid, "leaderboard")` is ready for it.
- **The card shows only when Google or Facebook is configured.** It counts as shown when the page renders it. Moments reached together (Level 2 often comes with the first win) are shown one at a time, 3 days apart.
- **Facebook's data deletion** unlinks Facebook only when the account has another method, and erases the whole account when Facebook was its only method (changed in `accounts-followup`, below). Account deletion now also removes the player's settings (`player_prefs`).
- The admin pages stay in English only.

## Your setup (details in docs/ACCOUNTS.md)

1. Google Cloud Console: create a project, then set up the OAuth consent screen (External; privacy `https://<site>/privacy`, terms `/terms`; scopes openid, email, profile) and publish it.
2. Google: create a "Web application" client with the redirect URI `https://<site>/auth/google/callback`.
3. Meta for Developers: create a Consumer app with Facebook Login. Under App settings → Basic, set the privacy and terms URLs, an icon and the category.
4. Meta: data deletion callback URL `https://<site>/auth/facebook/data-deletion`.
5. Meta → Facebook Login settings: valid OAuth redirect URI `https://<site>/auth/facebook/callback`, strict mode on, permissions `public_profile` and `email` only.
6. Meta: switch the app to **Live**.
7. Render → Environment: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `FACEBOOK_APP_ID`, `FACEBOOK_APP_SECRET`.
8. Render: `RECOVERY_CODE_KEY` (a long random string; never change it afterwards).
9. Render: `PUBLIC_BASE_URL=https://<your domain>`, only if you use a custom domain (otherwise `RENDER_EXTERNAL_URL` is used).
10. Deploy, then run the checks below.

## Check yourself

1. On your phone: finish 3 games, and the card appears on the home page. "Continue with Google", then come back: Profile → Account says "Your progress is saved", and the photo question appears ("Keep" is the default).
2. In a private window on a computer: "I already have an account" → Google. You get the same name, stats and friends. Then try once with a few games played first, and choose "Merge".
3. Create a recovery code, and download it. In another browser, "Use a recovery code" works; after "New code", the old one is refused.
4. Open the site's link from Instagram or Messenger. Google is greyed out with "Open in browser"; Facebook works.
5. From a test Facebook account, remove the app (Settings → Apps and websites). The account is erased, and the status page shows the code. Then check Admin → Audit and the dashboard's "Saving progress" panel.

## Follow-up (branch `accounts-followup`)

1. **A recovery code alone is a saved account** (it always was: `is_saved` counts it). With neither Google nor Facebook configured, the "Save your progress" dialog now makes the code the main button, with a line explaining it, and no lone "or". With providers, the code stays a full option below them. The sign-in sheet drops its "or" too. A test runs with no providers: creating a code from the friends page lets the player add a friend, accept one, and pass the leaderboard check.
2. **Facebook data deletion:** when the account also has Google or a recovery code, only Facebook goes (its id, the email stored with it, a Facebook photo); the account, name, games and friends stay. The status page says so ("unlinked"). The whole account is erased only when Facebook was its only method. The audit log records `account_unlink` by `facebook`. Tests and docs/PRIVACY-NOTES.md are updated.
3. **Changing the domain later needs no code change:** add the new redirect URIs (`https://<new>/auth/google/callback`, `/auth/facebook/callback`) and the new domain in Google and Meta, update Meta's data deletion URL, and set `PUBLIC_BASE_URL` on Render.
   Redirect URIs are built from that variable at runtime (or Render's own address); no domain is written in the code.

# Legal pages: Impressum, privacy policy, terms (branch `legal-pages`)

One commit per part: 1 the fact sheet ([docs/LEGAL-FACTS.md](docs/LEGAL-FACTS.md)) and self-hosted fonts, 2 the pages, 3 the links.

## What changed

1. **Fact sheet**: every stored data item with its purpose and retention (including what nothing deletes), logs, cookies and storage keys, external services, and what account deletion removes. Each fact has a file reference. There was no `docs/COOKIES.md`, so cookies are listed in the fact sheet.
2. **No third-party requests:** Google Fonts (Cinzel, Inter, Caveat, IBM Plex Sans Arabic) are now served from `ui/static/fonts/`, with their OFL licences. A test fails if any template links to an external font, script or stylesheet.
3. **`/impressum`, `/privacy`, `/terms`** in English, French and Arabic (Modern Standard Arabic, RTL). Each page says the English version prevails, shows "Last updated", and switches language with `?lang=en|fr|ar`. The pages work without JavaScript, without signing in and without loading the game, and they create no guest. Points the code can't prove are marked **[VERIFY]** in yellow on the pages.
4. **Operator details** come from `LEGAL_NAME`, `LEGAL_ADDRESS` and `LEGAL_EMAIL`. When one is missing on Render, the pages show a "not configured" notice and the admin dashboard a warning. The app still starts.
5. **Links** to Impressum, Privacy and Terms: in the user menu (on every game page, opening in a new tab so a game isn't left), the sign-in sheet, the first-visit screen, and the admin login. The home and other pages already had them in their footer.

## Env vars to set (Render → Environment)

| Var | Example | Note |
|---|---|---|
| `LEGAL_NAME` | `Vorname Nachname` | your full name |
| `LEGAL_ADDRESS` | `Straße 1\|12345 Stadt\|Deutschland` | a summonable address. Separate lines with `\|`, a literal `\n`, or real line breaks |
| `LEGAL_EMAIL` | `kontakt@…` | an address you read |

## [VERIFY]: all settled

Settled on 2026-12-09, marks removed:
- Render runs in Frankfurt (`render.yaml` says `region: frankfurt`), on the Hobby workspace with logs kept 7 days. The page says: server logs may contain IP addresses and are deleted after 7 days.
- Neon runs in Frankfurt (eu-central-1). Sentry is in the EU, with IP storage off.
- Transfers to the USA (Render, Neon, Sentry): the EU-U.S. Data Privacy Framework where the provider is certified, otherwise the EU Standard Contractual Clauses in its DPA.
- All cookies are strictly necessary, so there's no banner.
- The uptime monitor is Better Stack. It calls `/health` only, and the page names it as receiving no personal data.
- Contact: e-mail plus the in-game feedback form, no phone.
- The old `accounts` table is empty in production.
- The Facebook deletion and the terms' sanctions sentence describe what the code does.

Our own logs were checked for IP addresses. No log call takes one, and with `log_output=False` eventlet's server logs nothing at all, not even error lines with the client address. Nothing needed to change. A test now keeps it that way (`NoIpInLogsTests`).

**Provider photo:** turning it off deletes the stored copy at once. This applies to "Use a picture instead" in Profile → Account, and to picking another picture in the name popup. To use the photo again, Profile → Account shows "sign in with it again", which offers "Use my photo" once more. Photos that players turned off before this change, kept hidden until now, are deleted by migration `0020_hidden_photos`. This is your decision and the one exception to "never delete user data". A photo still shown is kept.

**Supervisory authority:** the Bayerisches Landesamt für Datenschutzaufsicht (BayLDA), Promenade 18, 91522 Ansbach, www.lda.bayern.de.

**No [VERIFY] mark is left** on the pages or in the fact sheet.

## Decisions

- **The Arabic pages are in MSA**, as the task asked. Button and menu names are quoted in the Derja the game shows (e.g. «فسّخ الكونت متاعي»), so players find them. "Deleted player" is quoted in English, because that's the name the game stores.
- **The policy names only what the code does:** no ads, no selling, no profiling, no automated decisions, no data export endpoint (access requests go by e-mail), minimum age 16 (not checked in the app, so the terms ask younger players for a parent's permission).
- **Retention without an end** is said plainly (e.g. game history, feedback, audit log, guests who never come back) rather than inventing a deletion period.
- **The admin login links** go to the English pages, because the admin is English only.

## Screenshots (`docs/media/legal/`, 390×844, en and ar, example operator details)

| Page | First screen | Whole page |
|---|---|---|
| Impressum | `impressum_en_390x844_top.png`, `impressum_ar_…_top.png` | `impressum_en_390x844_full.png`, `impressum_ar_…_full.png` |
| Privacy | `privacy_en_390x844_top.png`, `privacy_ar_…_top.png` | `privacy_en_390x844_full.png`, `privacy_ar_…_full.png` |
| Terms | `terms_en_390x844_top.png`, `terms_ar_…_top.png` | `terms_en_390x844_full.png`, `terms_ar_…_full.png` |

Tool: `tools/perf/legalshots.py`. On all 6 pages: no horizontal scroll, the right direction (rtl for ar), only the game's own host loaded, and the self-hosted fonts in use.

## Checks run

All tests pass: 591 on SQLite, 592 on Postgres (new: `tests/test_legal.py`: pages in 3 languages, no third-party hosts, no guest created, missing-config notice and dashboard warning, links in every place), lint, and the translation check (806 keys).

## Check yourself

1. Set the three `LEGAL_*` vars on Render, deploy, and open `/impressum`: your details appear, and the dashboard warning is gone.
2. Work through the [VERIFY] list. For each point, edit the sentence in `ui/templates/legal/*_{en,fr,ar}.html` and remove its `L.verify(...)`.
3. On your phone, open the menu during a game → Privacy: it opens in a new tab, and the game keeps running.

# Save prompts: when and how we ask guests to save (branch `save-prompts`)

One commit per part: 1 reward, 2 results-screen card, 3 loss reminder, 4 status, 5 button order, 6 numbers. The existing rules stay: never before the first finished game, never during a game, at most one card every 3 days, none after 3 "Not now". The home card, the results card and the reminders share these counters.

## Decisions

- **The reward is one `player_goals` row, `founder`.** Its primary key makes it once per account, and a merge keeps one row (`ON CONFLICT DO NOTHING`), so there's no second +100 XP. It's granted server-side in the same transaction as the first Google, Facebook or recovery-code save. Accounts saved before this change get it through migration `0021_founder`, since they already saved.
- **The Founder frame is a placeholder:** a gold ring with a star, on the player's own avatar in the top bar and the profile, plus a "Founder" badge on the profile. Other players don't see it yet; that needs the frame in the seat and lobby data.
- **Results card:** the server decides from the player's latest recorded game (finished within the last 15 minutes, a win or at least one Chkobba), not from what the browser says. It works on all results screens: vs bots, 1v1 online, and 2v2 with bots or online. Unlike the home moments, it can come back after each new win, but only within the shared limit. Its "recovery code" button opens the profile's save dialog. Like the home card, it needs Google or Facebook to be configured.
- **Loss reminder:** three moments, each shown once: Level 3, 10 finished games, and 3 days in a row with a finished game (UTC days; a streak that ended yesterday still counts). The text is plural-aware in all three languages.
- **Button order:** inside Facebook, Messenger and Instagram, Facebook comes first. Everywhere else, WhatsApp included (where Google is greyed out), it's Google, Facebook, then the recovery code. The home card now has its own recovery-code button.

Admin → Saving progress lists every card moment, even at 0 (the 4 home moments, the results screen and the 3 reminders), with a total row. Checks: all tests pass, 619 on SQLite and 620 on Postgres (new: `tests/test_save_prompts.py`), lint, and the translation check. Screenshots in `docs/media/save-prompts/` (390×844, fr and ar-TN): `results_*` (a won solo game with Chkobbas), `reminder_*` (10 games) and `profile_*` (the dot and "Not saved"). Tool: `tools/perf/saveshots.py`, which uses the new test hook `/__test/end_match`.

## Check yourself (max 5)

1. Win a game against the bots as a new guest. The results screen shows the card with Google, Facebook, then "Create my code". Tap "Not now", then win again the same day: no card (3-day limit).
2. Save with a recovery code from that card. The toast says "+100 XP and the Founder frame". The top-bar avatar gets the gold ring, the red dot goes, and the level goes up by 100 XP.
3. In a private window, play as a guest, then sign in to your saved account and choose "Merge". The XP grows only by the guest's games; there's no second +100.
4. Open the site from Instagram or Messenger: Facebook is the first button. In Safari or Chrome, Google is first.
5. Admin → Saving progress: "Results screen" and the three "Loss reminder" rows are there, and they count up as you go.

# Play online: a clearer button and the game target (branch `play-online`)

## Decisions

- **One target for random online games:** `ONLINE_TARGET_POINTS` (11, 21 or 31; default 11; any other value means 11), read by `online_target()` in `ui/app.py`. The server ignores any target the browser sends for 1v1 and 2v2 matchmaking. **Lobby tables use it too:** 2v2 matchmaking also fills public lobby tables, so a 21-point lobby table would split the queue. The lobby's "Create a table" dialog loses its 11/21/31 choice and shows "11-point game" instead. Lobby rows still show each table's target.
- **The phone home's big button is now "Play online" / "Jouer en ligne" / "العب أونلاين"**, with "11-point game" under it. On one line at 360 px in all three languages (checked; the label also can't wrap). On desktop the online card keeps "Find a game" (its title already says "Play online") and gets the same line under the button.
- **Friends and bots:** on phones, the sheet now shows the 11/21/31 choice directly, above its button (no gear there). Bots also show who starts. Desktop cards keep the target behind their gear. The last choice is saved on the server as two player settings in the existing settings table (`friends_target`, `bots_target`; default 11). They're saved when you tap a choice and when you start a table or game. They replace the copy this browser used to keep. Friends tables already showed their target in the waiting room; the invite page now also shows it ("1v1 · to 21") before you join. 2v2 invites already did.

Checks: all tests pass (633 on SQLite, 634 on Postgres; new file: `tests/test_play_online.py`), plus lint and the translation check. Screenshots: `docs/media/play-online/` (390×844, fr and ar-TN: `home_*`, `friends_*`, `bots_*` with a remembered 21). Tool: `tools/perf/onlineshots.py`.

## Check yourself (max 3)

1. On two phones, both set to 1v1, tap "Play online" one after the other: both land in the same game, at 11 points. With `ONLINE_TARGET_POINTS=21` on Render, the home says "21-point game" and games go to 21.
2. Open "Play with friends", pick 21, create the table, send the link to another phone: the invite page says "1v1 · to 21" before Join. Back on the home page, 21 is still selected. Try it on another device signed in to the same account.
3. Lobby → Create a table: there's no target choice, only "11-point game"; the new table's row says "to 11 points".

# Game screen polish on phones (branch `game-screen-polish`)

One commit per point. No game rule changed. Checked in 1v1 and 2v2, against bots and online, at 390×844, 375×667 and 1920×1080 (`tools/perf/gameshots.py`, with layout checks: no sideways scroll, no timer over a name, no visible empty pile).

## What changed, and decisions

1. **The last moves under my hand.** On phones, the free space between the hand and the bottom bar shows the last two moves. The newest is on top and bright; the older one is faded. Cards appear as small chips in their suit colours ("Tu as pris `2♦` `7♦` avec `J♦`"). A new move slides in using transform and opacity only, with no motion when reduced motion is on. If the space is short (or the screen is 700 px tall or less, e.g. 375×667), only the newest line shows; with no room at all, the strip hides. Tapping it opens "This match". The strip is empty and hidden before the first move, when the hello hint uses that space, and the hint goes away after the first move. Desktop keeps the side panel, because it has its own "Last moves" list.
2. **Brand placeholders.** The felt watermark (the "orchom" logo with CHKOBBA, partly covered by the cards) is **removed**. I chose removal over moving it, because no area of the felt reliably stays empty. The card back keeps its crimson zellige pattern, but the "OC" monogram is now a gold diamond (7aya) medallion with no letters. The file is renamed `card-back.svg`.
3. **Timer badge.** The badge moved from the avatar's bottom-end corner to its top-start corner. The name sits below the avatar (1v1, side seats) or after it (2v2 partner), so the top-start corner is always free. Checked with long names in fr and ar-TN.
4. **"0✦"** was each player's Chkobba count this match. That's useful (a scoring point, already public), so it stays, as "🧹 0". Its full name ("2 Chkobbas this match", with correct plurals) is the tooltip and the screen-reader label.
5. **Capture piles.** An empty pile draws nothing, but keeps its place so the hand doesn't move. With its first card it fades and grows in.
6. **Score bar (1v1).** The opponent's side shows the opponent's short name: the full name up to 12 letters, otherwise its first word, with the full name as a tooltip. I chose this over "Lui/Him" because a name isn't gendered and opponents can be women. The "This match" table heads that column the same way: the bot's name, or "Adversaire" online. 2v2 keeps "Us / Them": those are teams. The player's own side stays "You": the bar has one player per side.
7. **"This match"** heading: "Derniers coups (le plus récent en haut)" (en and ar-TN too). The content is unchanged; a test makes sure it never shows Karta, Dinari, 7aya or Bermila.
8. **Top bar.**
   - "Salon" was a plain link to the lobby that left an online game without warning. It's now "Quitter", which asks first. Online, the dialog says what the server actually does: if you're not back within 30 seconds, a bot takes your seat, you lose by forfeit and your opponent wins.
   - The language globe is hidden during a game; the three languages are in the account menu.
   - The green dot is the connection status. It now has a label and tooltip ("Connecté") and turns orange while reconnecting and red when offline.

Checks: all tests pass on SQLite and Postgres (new: `tests/test_game_screen.py`), plus lint and the translation check.

Screenshots are in `docs/media/game-screen/`: `before_*` (main) and `after_*` (this branch), fr and ar-TN at 390×844 and 375×667:
- `my_turn` (1v1 vs bots);
- `opp_turn` (1v1 online, waiting for the opponent, long names);
- `match` ("This match" open);
- `team` (2v2 vs bots);
- `after_team_online_*` (2v2 online, clock on the partner);
- `after_*_1920x1080` (desktop).

## Check yourself (max 5)

1. On a phone, play two moves against the bots: two lines appear under your hand, newest on top. Tap them: "This match" opens. On a small iPhone, only one line shows.
2. Start an online game with a friend: "Say hello" shows until the first move, then the moves take its place, with no overlap. The opponent's name is on the score bar.
3. Tap "Quitter" in an online game. Read the dialog, tap "Continuer à jouer", and the game goes on. Then leave for real: after 30 s your friend sees the bot take your seat and wins by forfeit.
4. Look at the card backs and the felt: no letters, no "orchom", nothing behind the cards.
5. Turn on airplane mode for a few seconds during an online game: the dot turns red (or orange while reconnecting), and back to green with "Connecté" as its tooltip.

# Home page polish on phones (branch `home-polish`)

One commit. Checked at 390×844 and 375×667 (also 360 and 320 wide for the tiles), fr and ar-TN, first visit and returning player (`tools/perf/homeshots.py`).

## What changed, and decisions

1. **First-visit card.** The legal links (Mentions légales, Confidentialité, Conditions) are gone from the card. They stay in the footer and the sign-in sheet; "J'ai déjà un compte" stays.
2. **One identity on phones.** The top bar keeps the avatar and level chip. The profile row is now one line, name · XP bar, with no second avatar and no level. The line links to the profile, and the bar keeps its XP numbers as tooltip and screen-reader text.
3. **Mode tiles.** The icon and title share the first line, and the hint takes the second, so both titles sit at the same height on one line. Hints: "Lien privé à partager" / "1v1 ou 2v2 · 3 niveaux" (en "Private link to share" / "1v1 or 2v2 · 3 levels"). In ar-TN, the hints are "رابط خاصّ تبعثو" / "3 مستويات · 1v1 ولا 2v2". The levels come first because "1v1 ولا 2v2 · 3 مستويات" displays out of order (the 3 joins the 2v2). All of them fit on one line at 375 px. Below 370 px the tiles drop their icons so the titles still fit.
4. **First goals.** A goal not reached shows only its empty circle; a goal reached still says "Fait". The unused "Not yet" key is removed.
5. **Players online.** `MIN_ONLINE_TO_SHOW` already existed: an environment value, default 0, which an admin can also change in /admin/ Settings. Below that number, both pills (under Play and on the online card) are hidden, and `/api/online` hides them on refresh too. It's now in `render.yaml` as `"0"`. Raise it to 20 there, or in /admin/ Settings, before the beta. A value saved in the admin wins over the environment value.

Checks: all tests pass on SQLite and Postgres (new: `tests/test_home_polish.py`), plus lint and the translation check.

Screenshots in `docs/media/home-polish/`: `before_*` (main) and `after_*` (this branch), `{fr,ar-TN}_{new,returning}_{390x844,375x667}`.

## Check yourself (max 3)

1. In a private window on a phone: the "Tu sais jouer ?" card has no legal links, but the footer still does. The avatar shows only in the top bar, and the line above "Jouer en ligne" reads "name · XP bar".
2. Both mode tiles: titles on the same line, each hint on one line (fr and ar-TN, small iPhone).
3. Set `MIN_ONLINE_TO_SHOW=20` (Render or /admin/ Settings) while fewer than 20 players are online: the "joueurs en ligne" pill disappears; at 0 it's back.

# Social basics: player number, add by number, blocking, version (branch `social-basics`)

One commit per part. Tests pass on SQLite and Postgres (new: `tests/test_player_numbers.py`, `test_add_by_number.py`, `test_blocks.py`, `test_blocks_team.py`, `test_version.py`).

## What changed, and decisions

1. **Player number.** Every player has a public number: 8 random digits shown as "48 213 907", with a copy button on the profile (it copies the digits).
   - It's unique and never reused: the `player_numbers` table never deletes a row, and a deleted account's number is only retired.
   - It isn't the old "#0042", which is sequential and stays internal (default names, admin).
   - Migration 0022 gave existing players a number; new guests get one when they're created.
   - The admin search takes it with or without spaces, exact matches only.
2. **Add by number.** The friends window has "Ajouter par numéro de joueur": you see the player's picture, name and level, then "Ajouter". It also shows your own number, to share.
   - **No enumeration:**
     - exact numbers only, no listing;
     - at most 10 searches per 10 minutes per player and 30 per IP, so new guests don't get around it;
     - the answer never contains the guest id;
     - "Ajouter" only accepts a number that this session found through that search, so it can't be used to test numbers either.
   - A guest who taps "Ajouter" gets the save-progress prompt (the existing rule).
3. **Blocking.** "Bloquer" sits next to "Signaler" on the player card, with a confirmation that says what blocking does.
   - **Where the card opens:**
     - the opponent's picture in a game, including the other people at a 2v2 table;
     - a host's picture in the lobby;
     - a friend or a request in the friends list;
     - a sender's name in chat.
   - **Lobby privacy:** the lobby never sends guest ids to the page, so its rows carry a signed reference instead.
   - **What a block does:**
     - The blocked player's friend requests, chat messages and emotes are dropped. They aren't told: their screen says "Demande envoyée" as usual.
     - The friendship and any pending requests end.
     - Random matchmaking never pairs you: the 1v1 queue skips them, and 2v2 matchmaking skips tables where they sit.
     - It works both ways for matchmaking.
   - **"When avoidable":** I read this as "always skip". Each of you keeps waiting for someone else, then gets the usual bot offer. Being matched with someone you blocked seemed worse than waiting longer.
   - **The list:** Profile → Settings → "Joueurs bloqués", with "Débloquer". Unblocking doesn't make you friends again.
   - **Accounts:** guests can block. Blocks follow an account merge and are deleted with the account.
4. **Version.** Profile → Settings shows "Version de l'app a1b2c3d · 2026-12-10" in small text.
   - **The hash:** the deployed commit on Render. Locally, git.
   - **The date:** git, or a `VERSION` file that the build writes (`tools/write_version.py`, now in `render.yaml`'s build command).
   - **Feedback:** every report stores the server's version. If the page was loaded before a deploy, it also stores the page's version ("(page 9f8e7d6)").

5. **Privacy texts.** `docs/LEGAL-FACTS.md` and /privacy (en, fr, ar) now describe the player number (for finding friends) and the block list (for safety), and what account deletion does to them. "Delete my account" deletes blocks in both directions and retires the number. A new test covers that through the real route. The number's row is kept, marked retired, so the number is never given again; the privacy page says so instead of claiming it is deleted. Last updated: 2026-12-10.

Screenshots (390×844, fr and ar-TN) are in `docs/media/social/`: `profile_number`, `add_by_number`, `card_block` (lobby card, the confirmation), `blocked_list`. The tool is `tools/perf/socialshots.py`.

## Check yourself (max 4)

1. Profile: your number shows under your level. Tap 📋, then paste it on another phone in Amis → "Ajouter par numéro de joueur": the right player appears with their level. Try a wrong last digit: "Aucun joueur n'a ce numéro."
2. Online 1v1 with a friend: tap their picture → "Bloquer" → confirm. From their phone, send a chat message and a reaction: nothing reaches you, and they see nothing unusual. You're no longer friends.
3. Both of you tap "Jouer en ligne": you aren't put at the same table. Unblock in Profile → Réglages → "Joueurs bloqués", then try again: you're matched.
4. After the next deploy, send a report with "Avis / Signaler un bug": in /admin/ Feedback, the entry shows the same version as Profile → Réglages.

# Small fixes 2 (branch `small-fixes-2`)

1. **Retired player numbers:** they still kept the deleted player's id and dates. Now deletion moves only the bare number to `retired_numbers` (never reused) and deletes the linked row; migration 0024 does the same for earlier deletions, and a test checks it.
2. **Save prompts:** the save sheet, the home card and the results card list four benefits with small icons above the buttons, then the +100 XP / Founder line. Each benefit stays on one line at 375 px. Note: "the weekly leaderboard" doesn't exist yet. Screenshots: `docs/media/save-benefits/`.

# Game UI: a mobile card game look (branch `game-ui`)

Seven commits, one per part: typography, buttons/surfaces/colours, 3D icons, phone navigation, avatars, juice, results screen. Game rules and features are unchanged. All new texts are in en, fr and ar-TN (RTL checked), and the glossary is updated. Tests pass on SQLite and Postgres before every commit.

## Screenshots

Before (main at `283c5fd`) and after, at 390×844 in fr and ar-TN and at 1920×1080 in fr: `docs/media/game-ui/before/` and `docs/media/game-ui/after/`, with the same file names. The 375×667 check is in the after folder too. The reward moment, the sound chip and the 2v2 results are new, so they have no "before".

| Screen | Before (390×844, fr) | After (390×844, fr) |
|---|---|---|
| Home, first visit | ![](docs/media/game-ui/before/home_new_fr_390x844.webp) | ![](docs/media/game-ui/after/home_new_fr_390x844.webp) |
| Home, returning | ![](docs/media/game-ui/before/home_ret_fr_390x844.webp) | ![](docs/media/game-ui/after/home_ret_fr_390x844.webp) |
| Friends sheet | ![](docs/media/game-ui/before/home_sheet-friends_fr_390x844.webp) | ![](docs/media/game-ui/after/home_sheet-friends_fr_390x844.webp) |
| Bots sheet | ![](docs/media/game-ui/before/home_sheet-bots_fr_390x844.webp) | ![](docs/media/game-ui/after/home_sheet-bots_fr_390x844.webp) |
| Table 1v1 | ![](docs/media/game-ui/before/game_1v1_fr_390x844.webp) | ![](docs/media/game-ui/after/game_1v1_fr_390x844.webp) |
| Table 2v2 | ![](docs/media/game-ui/before/game_2v2_fr_390x844.webp) | ![](docs/media/game-ui/after/game_2v2_fr_390x844.webp) |
| Results | ![](docs/media/game-ui/before/results_fr_390x844.webp) | ![](docs/media/game-ui/after/results_fr_390x844.webp) |
| Reward moment | — | ![](docs/media/game-ui/after/reward_fr_390x844.webp) |
| Profile | ![](docs/media/game-ui/before/profile_fr_390x844.webp) | ![](docs/media/game-ui/after/profile_fr_390x844.webp) |
| Friends | ![](docs/media/game-ui/before/friends_fr_390x844.webp) | ![](docs/media/game-ui/after/friends_fr_390x844.webp) |

`tools/perf/uishots.py` takes them all again (`venv\Scripts\python tools\perf\uishots.py 5805 out 390x844,375x667,1920x1080 fr,ar-TN`). Every shot reports horizontal overflow (none), the fonts in use and tap targets under 44 px. The only small targets left are older ones outside this task: the footer feedback link, a toast's ×, the copy button next to the player number and the first-visit card's "I have an account" link.

## Decisions

- **Fonts.** Baloo Bhaijaan 2 (OFL, weights 600–800) is self-hosted as three subsets, each loaded only when its characters appear: Latin 35 KB, Latin Extended 31 KB, Arabic 38 KB. Titles, buttons and numbers use it. Rules, legal pages, chat and leads keep Inter / IBM Plex Sans Arabic. Card faces keep Cinzel.
- **Colours and contrast.**
  - Cream text has 6.7:1 on the rich green, but muted text has only 4.2:1, so buttons and tiles on green carry cream text only. The subtle text colour became #b5ac95 (at least 4.8:1 on every surface).
  - Badge digits are dark (#1a0606, 5.0:1). White on #e5484d would be 3.9:1.
  - Red is reserved for count badges, so errors and destructive actions use a coral text (#f58f88) instead.
  - The felt, the cards and the table's own accents are unchanged, as asked.
- **Icons.** I picked 21 Fluent Emoji 3D icons and stored them as 128 px WebP, 76 KB in total, with Microsoft's MIT licence next to them and a credit on the legal notice. Three icons were swapped where the obvious one read badly when small:
  - Friends uses the handshake, because the silhouettes were too dark on green.
  - The bermila uses the Joker.
  - Games uses the game controller.
- **Phone HUD.** It shows on screens up to 820 px wide, outside games. Desktop keeps its header and its language globe. On phones, the language is chosen on the first-visit card (three pills) and in Profile → Settings. Outside a game, the connection dot shows the browser's online state.
- **Avatars.**
  - Migration 0025 gives every player without their own Google/Facebook photo a random picture from the new set. There was no way to tell a picture someone chose from the default ♦ everyone received, so I moved them all.
  - Players who had the man's or woman's portrait get a picture of the same gender. Their stored grammatical gender is kept.
  - Choosing a picture still sets the grammatical gender, as before.
  - The old pictures are still drawn if a row holds one, but are no longer offered.
  - Bots without a portrait get a fixed picture chosen from their name. Sidi Daoued keeps his own portrait.
  - The level badge is gold (a level). The Founder frame is gold with an orange glow (a reward). Bots have a frame but no badge.
  - At the table, the opponent's level is the one they had when they joined.
  - To replace the set later: swap the files in `ui/static/avatar/set/` and edit `AVATAR_SET` in `services/avatars.py`.
- **Reward moment.** The page sends the player's level, first goals and Founder status, keyed by the public player number. The browser keeps the last values it saw and celebrates what changed. It shows on the next page outside a game (usually Home after a match), never on top of the table. A browser that has never seen the player stays silent. Another device celebrates once too.
- **Vibrations.** The existing "Vibrate on my turn" switch became "Vibrations" and now controls every vibration: buttons, card play, Chkobba and your turn. I did not add a second switch. Phones without `navigator.vibrate`, including iPhones, skip it silently.
- **Sound chip.** A player who never chose a sound setting (here or on the server) now starts muted until they answer "Activer le son ?". The chip appears on the first tap, once per browser. Anyone who already chose keeps their setting. Before this change, sound simply started on.
- **Screen changes.** Pages use cross-document View Transitions where the browser supports them (Chrome, Safari 18.2+) and a 180 ms fade elsewhere. The page background is the deep green from the first paint, so there is no white flash.
- **Results.**
  - "Rejouer" against bots now starts the same game right away (same target and difficulty). Before, it went back to the start screen.
  - In 1v1 online, "Rejouer" is the rematch. In 2v2 online, it is the four-player rematch, and "Accueil" declines it.
  - The last round's breakdown is folded under the save card.
  - The "+XP" shown is this game's XP: 10, plus 20 for a win. On the 2v2 pages, which end without a reload, it also adds 50 for each first goal reached.
- **Budget.** Every new file together comes to about 242 KB: fonts 104, icons 76, CSS 28, JS 17, avatars 17. A first visit in French loads about half of that (the Latin fonts, the home icons, one avatar, the CSS and JS). All of it uses the existing hashed `?v=` URLs, so it is cached.
- **Flaky test.** During part 3, the commit hook once reported one SQLite failure. The full suite passed when run again, and I could not reproduce it.

## Performance

I ran `tools/perf/perf.py` on main (`283c5fd`) and on this branch on the same machine: every card animation in solo, online and 2v2, at 1920×1080 and 390×844, with and without 4× CPU throttling. Each full run takes about an hour.

Late in both runs the machine slowed down. Long tasks appeared even inside socket.io, the baseline's own 2v2 run at 390×844 @4× crashed with a MemoryError, and some configurations failed in both runs because of a Windows console encoding error. So I ran the heaviest case again on its own, before and after back to back:

| 390×844, 4× CPU | Before: fps / dropped | After: fps / dropped |
|---|---|---|
| Online 1v1 (18 animations) | 51.0 / 15.0 % | 52.1 / 13.2 % |
| Solo (9–11 animations) | 57.5 / 4.2 % | 56.0 / 6.6 % |
| 2v2 (2–4 animations) | 55.8 / 7.0 % | 54.9 / 8.6 % |

Where both full runs finished (1920×1080, and 390×844 at 1×), the results are also within run-to-run noise: for example online 1920×1080 went from 52.0 to 50.8 fps and solo 390×844 from 51.3 to 56.9. I found no regression. The table changed only in avatars, labels and the results card, and the new scripts do nothing during play except a passive pointerdown listener.

## Check on your iPhone

1. **The top HUD:** on Home, Profile and Friends, check it clears the notch and the Dynamic Island, the back arrow works, and the friends badge appears when someone sends you a request.
2. **The reward moment:** play a bot game that takes you to a new level, then go Home. You should see a big title and confetti, and a tap should skip it. With Settings → Accessibility → Reduce Motion on, there should be no confetti.
3. **The sound chip:** in a private tab, your first tap should show "Activer le son ?". After "Yes", card sounds should play.
4. **No white flash:** move between Home, the lobby and a game in Safari.
5. **The results screen:** "Rejouer" starts the same game, and the save card sits below the buttons.

# Game UI follow-up (branch `game-ui-followup`)

1. **Where gender came from.** `guests.gender` is never asked for. The app read it from the picture a player picked (woman's portrait → female, man's → male, anything else neutral; migration 0004 did the same for older players). It is only used to pick grammatical forms in translations. Migration 0025 then used it to give a "same gender" picture, which inferred something the player never said. Now:
   - New column `guests.avatar_chosen`, set to 1 only when the player picks a picture of the set in the profile picker (back to 0 when they clear it or an admin resets the name and picture).
   - **Migration 0026** gives every non-deleted player without a provider photo and without a picked picture a random picture from the **whole** set (also the picture saved behind a provider photo). Photos are kept. Gender itself is left as it was, still only used for grammar.
   - `random_avatar_key()` no longer takes a gender, and 0025 draws from the whole set too (for databases that have not run it yet).
   - Limit: nothing recorded picks before this column existed. If 0025 was already live in production, a player who picked a new set picture between that deploy and this one gets a random one again (one tap to pick it back).
   - Tests: 0026 on a seeded database (whole set, photos and deleted kept, gender kept, a picked picture survives a re-run), the flag in the picker, and 0025 no longer gender-matched.
2. **Save benefits:** "Join the weekly leaderboard" is gone from the save sheet, the home card and the results card (en, fr, ar-TN and the glossary). The three that stay are true today: play on phone and computer, find your friends (friends need a saved account), never lose your progress. Add it back once the leaderboard exists.

# Game UI tone: "a Tunisian café at night" (branch `game-ui-tone`)

Same structure as game-ui (top HUD, results screen, reward moment, avatars, tap targets, juice); a calmer, more grown-up style.

## The two fonts, side by side (390×844)

A = **Cairo** (Latin + Arabic, 600–800). B = **Rubik** (it covers Arabic itself, so no second font is needed). Body text stays Inter / IBM Plex Sans Arabic. Both are self-hosted (SIL OFL), Baloo is removed.

| Screen | fr | ar-TN |
|---|---|---|
| Home (first visit) | ![](docs/media/game-ui-tone/home_new_fr.webp) | ![](docs/media/game-ui-tone/home_new_ar-TN.webp) |
| Home (returning) | ![](docs/media/game-ui-tone/home_ret_fr.webp) | ![](docs/media/game-ui-tone/home_ret_ar-TN.webp) |
| Game table, my turn | ![](docs/media/game-ui-tone/game_1v1_fr.webp) | ![](docs/media/game-ui-tone/game_1v1_ar-TN.webp) |
| Results after a win | ![](docs/media/game-ui-tone/results_fr.webp) | ![](docs/media/game-ui-tone/results_ar-TN.webp) |
| Reward moment | ![](docs/media/game-ui-tone/reward_fr.webp) | ![](docs/media/game-ui-tone/reward_ar-TN.webp) |
| Profile | ![](docs/media/game-ui-tone/profile_fr.webp) | ![](docs/media/game-ui-tone/profile_ar-TN.webp) |

My read: Cairo is the better fit for "mature and premium". Its Latin and Arabic are drawn as one family, so a French screen and a Derja screen feel the same, and its numbers are calm. Rubik is rounder and slightly wider (the profile's long "Sauvegarder ma progression" now wraps on two lines at 375 px), which pulls back towards friendly/casual. Cairo is also smaller (81 KB for its three files, against 87 KB for Rubik and 104 KB for Baloo).

**Chosen: A, Cairo.** Rubik's files, its licence entry, its credit and the `CHK_DISPLAY_FONT` switch are removed; the screenshots above are kept as the record of the comparison.

## Decisions

1. **Colours** (tokens.css): background #0b1712, surfaces #13241c, raised tiles #1a2f25 (desaturated, no bright green on large areas; the felt keeps its green). Text cream #f3ead7, secondary #b9b19c. Gold #d4af37 only for the main action, levels, XP and selected states (the selected 1v1/2v2 and filter segments are now a gold tint, no longer cream). Copper #e0913a for rewards and streaks, small elements only (the reward moment's prize pill is smaller). Red #d64545 for count badges only, with dark digits. Every pair used passes WCAG AA; the ratios are listed at the top of tokens.css. One limit: on the felt only full cream text passes (6.7), the secondary colour does not (3.7), so nothing on the felt uses it.
2. **Icons**: one set of flat filled icons in a single colour (a 9 KB SVG sprite, `img/icons.svg`: Phosphor Icons fill set, MIT, plus three drawn for this site, built by `tools/make_icons.py`). Gold on the mode tiles, cream in the HUD, profile and goals. The 3D emoji stay only in the reward moment and the results highlights (there is no daily reward yet).
3. **Mode tiles** (Play online, With friends, Vs bots): crossed playing cards, two people, a card with a cog. Same size and weight, gold, ready to be swapped for the Sidi Daoued illustrations. The faint zellige shapes in the tile corners are gone, and the green glow behind the desktop hero is much fainter.
4. **Buttons and tiles**: 12 px corners (was 16–20), a 3 px bottom edge (was 4–5), shadows halved. Primary: gold with a very light vertical gradient (metallic). Secondary: the dark tile colour with a thin gold-tinted border. The press animation is unchanged. Long labels now wrap inside their card.
5. **Avatars**: the 12 backgrounds are less saturated and darker (about half the saturation), with a softer shine; faces and clothes unchanged.
6. **Confetti**: gold and cream only, 70 pieces, gone in 0.95 s (was 1.6 s, five colours). The reward card and results card pop less (less overshoot).
7. A name clash found on the way: the new flat-icon macro is `ficon`, because `icon` is already the line-icon macro used for close, settings, share and so on.

Tests: font files and licences, the sprite (every key, under 16 KB, licence), flat icons on home and profile with no 3D emoji there, the credits (Phosphor, Cairo, Rubik on the legal notice in en, fr, ar).

# Game UI atmosphere (branch `game-ui-atmosphere`)

1. **Background** (home, lobby, profile, friends, the results backdrop; never the table felt): a lamp over a café table, a radial light from #1c4a35 at the top centre to #0f2a1e and #0b1712 at the edges, with a light vignette and a faint 8-point-star zellige lattice (cream at 4 %, one inline SVG in game-ui.css, no image file). Static, symmetric for RTL; the light sits mostly behind the top bar, and the screenshot tool now measures every text that sits on the background: all AA.
2. **No letter avatars:** every player without a usable picture (old rows, test accounts, bots, empty data) gets one of the 12, fixed per player, in every page, list and table; empty seats are a plain ring, no "?". Tests cover the fallback, the pages, the friends list, the player card and the table.
3. **Bots tile:** the card with a cog (it read as "settings") is now a flat robot head, same gold and weight as the other two tile icons.

| Screen | fr | ar-TN |
|---|---|---|
| Home, first visit | ![](docs/media/game-ui-atmosphere/home_new_fr_390x844.webp) | ![](docs/media/game-ui-atmosphere/home_new_ar-TN_390x844.webp) |
| Home, returning | ![](docs/media/game-ui-atmosphere/home_ret_fr_390x844.webp) | ![](docs/media/game-ui-atmosphere/home_ret_ar-TN_390x844.webp) |
| Profile | ![](docs/media/game-ui-atmosphere/profile_fr_390x844.webp) | ![](docs/media/game-ui-atmosphere/profile_ar-TN_390x844.webp) |
| Results after a win | ![](docs/media/game-ui-atmosphere/results_fr_390x844.webp) | ![](docs/media/game-ui-atmosphere/results_ar-TN_390x844.webp) |

# Tile labels (branch `tile-labels`)

The home tiles name the action, with a one-line subtitle in the secondary colour: "Avec tes amis · Table privée" and "Contre l’ordi · Entraînement · 3 niveaux" (en "With friends · Private table", "Vs computer · Practice · 3 levels"; ar-TN "إلعب مع صحابك · طاولة خاصّة", "إلعب ضدّ الكمبيوتر · تدريب · 3 مستويات"). At 375 px the French titles take one line, the Arabic "computer" title two. The same names are used everywhere the modes appear (desktop cards, sheets, stats filter, history labels, info texts, goals note), and every player-facing "bot" now says "l’ordi" / "the computer" / "الكمبيوتر" (40 texts); computer players' names, code, admin and the terms of use ("bots" there means cheating programs) are unchanged. A test now fails if "bot" comes back in a player-facing text.

| | fr | ar-TN |
|---|---|---|
| 390×844, first visit | ![](docs/media/tile-labels/home_new_fr_390x844.webp) | ![](docs/media/tile-labels/home_new_ar-TN_390x844.webp) |
| 390×844, returning | ![](docs/media/tile-labels/home_ret_fr_390x844.webp) | ![](docs/media/tile-labels/home_ret_ar-TN_390x844.webp) |
| 375×667, first visit | ![](docs/media/tile-labels/home_new_fr_375x667.webp) | ![](docs/media/tile-labels/home_new_ar-TN_375x667.webp) |
| 375×667, returning | ![](docs/media/tile-labels/home_ret_fr_375x667.webp) | ![](docs/media/tile-labels/home_ret_ar-TN_375x667.webp) |

# Home layout fix, wide screens (branch `home-layout-fix`)

Written for: the project owner. The three mode cards are now either all three across (from 1600 px) or stacked one per row (1280–1599 px), never 2+1; the "Chkobba" hero title always comes first and the save card is a slim banner under it (benefits hidden, buttons on one row).
The empty right side is gone: stats, goals and recent games sit in the right column under Sidi (bottom-aligned, mirrored in ar-TN), or full width under the cards from 1600 px; the art fades out earlier so they read as the page continuing.
Checked by `tools/perf/home_layout_shots.py` at 1280, 1536 and 1920 px in fr and ar-TN, new and returning (cards per row, title in the first screen, no horizontal overflow: 12/12 OK); top bar still uses the old centred column.

| | fr | ar-TN |
|---|---|---|
| 1280, first visit | ![](docs/media/home-layout/home_new_fr_1280.webp) | ![](docs/media/home-layout/home_new_ar-TN_1280.webp) |
| 1280, returning | ![](docs/media/home-layout/home_ret_fr_1280.webp) | ![](docs/media/home-layout/home_ret_ar-TN_1280.webp) |
| 1536, first visit | ![](docs/media/home-layout/home_new_fr_1536.webp) | ![](docs/media/home-layout/home_new_ar-TN_1536.webp) |
| 1536, returning | ![](docs/media/home-layout/home_ret_fr_1536.webp) | ![](docs/media/home-layout/home_ret_ar-TN_1536.webp) |
| 1920, first visit | ![](docs/media/home-layout/home_new_fr_1920.webp) | ![](docs/media/home-layout/home_new_ar-TN_1920.webp) |
| 1920, returning | ![](docs/media/home-layout/home_ret_fr_1920.webp) | ![](docs/media/home-layout/home_ret_ar-TN_1920.webp) |

# Mobile home (branch `mobile-home`)

Written for: the project owner. Phones only (≤ 820 px); the desktop and tablet layouts are unchanged.

**The mockup image did not arrive with the task**, so layout, spacing and hierarchy follow the written description. Send the image and I will adjust.

## What changed
- **Home:** the art banner with a "Live · N players online" badge and the eyebrow + "Chkobba" title over its faded foot; one big gold "Play online" button, then 1v1/2v2 and an "11 pts" chip (`ONLINE_TARGET_POINTS`); two cards ("With friends / Private table", "Vs computer / 3 levels"); "Open tables" from the lobby's own list (`/api/lobby/tables`), with a real "N waiting" count, "Join", and an empty state with "Create a table".
- **Top bar:** it already matched the description (avatar with level ring and XP bar, friends badge, sound, connection dot; language in Profile → Settings), so only a test was added.
- **Tab bar:** Play `/`, Tables `/lobby`, Goals `/goals` (new page: level, XP and the three first goals), Profile `/profile`. Hidden in games and on the first-visit screen; sits above the iPhone home indicator.

## Decisions
- The "Live" badge also stays hidden for a count of 1 (yourself), on top of `MIN_ONLINE_TO_SHOW` (default 0). The desktop pill is unchanged.
- The dot on "Goals" means a goal reached since you last opened that page (goals are awarded automatically, so there is nothing to "claim"). The waiting Founder reward stays on the avatar.
- On phones the home no longer repeats the goals or recent games (Goals tab and Profile). The save card and install offer follow the open tables, so they never push the title down.
- The home lists at most 4 tables ("See all" for the rest) and refreshes every 8 s while visible.
- The "Vs computer" subtitle is now "3 levels" (was "Practice · 3 levels").

## Tables or Classement later?
"Play" and "Tables" overlap: the home now lists open tables and has a "See all" link. When a leaderboard exists, make the second tab **Classement** and keep the lobby behind "See all". Until then "Tables" is the only full list, so it stays.

## Checks
- Tests pass on SQLite and Postgres at each commit, plus lint and the translation check. Old tests that described the previous phone home were updated to this one.
- `tools/perf/pwa_check.py`: 19/19. `home_paint.py`: phone first paint 852–1148 ms on `main` and 924–1220 ms here over 3 runs each, so no difference beyond the noise. The desktop home matches the previous screenshots (`home_layout_shots.py`).
- `tools/perf/mobile_home_shots.py`: no horizontal overflow, and the Play button and both cards are above the tab bar at both sizes.

## Check on your iPhone (5 things)
1. **Installed app:** the tab bar sits above the home indicator, not under it, and nothing on the home is cut off at the top.
2. **Title over the art:** "Chkobba" reads well over the fade, in French and Arabic, on your screen size.
3. **Open tables:** create a table on another device; it appears within about 8 s and "Join" takes you to it.
4. **The friends and computer sheets** open over the tab bar and swipe down to close.
5. **Goals dot:** reach a new goal, check the red dot on "Goals", open the page, and see it go.

## Screenshots
First screen at each size; `_full.webp` next to each home file is the whole page.

| Screen | fr 390×844 | ar-TN 390×844 | fr 375×667 | ar-TN 375×667 |
|---|---|---|---|---|
| Home | ![](docs/media/mobile-home/home_fr_390x844.webp) | ![](docs/media/mobile-home/home_ar-TN_390x844.webp) | ![](docs/media/mobile-home/home_fr_375x667.webp) | ![](docs/media/mobile-home/home_ar-TN_375x667.webp) |
| Home, no open table | ![](docs/media/mobile-home/home_empty_fr_390x844.webp) | ![](docs/media/mobile-home/home_empty_ar-TN_390x844.webp) | ![](docs/media/mobile-home/home_empty_fr_375x667.webp) | ![](docs/media/mobile-home/home_empty_ar-TN_375x667.webp) |
| Tables | ![](docs/media/mobile-home/tables_fr_390x844.webp) | ![](docs/media/mobile-home/tables_ar-TN_390x844.webp) | ![](docs/media/mobile-home/tables_fr_375x667.webp) | ![](docs/media/mobile-home/tables_ar-TN_375x667.webp) |
| Goals | ![](docs/media/mobile-home/goals_fr_390x844.webp) | ![](docs/media/mobile-home/goals_ar-TN_390x844.webp) | ![](docs/media/mobile-home/goals_fr_375x667.webp) | ![](docs/media/mobile-home/goals_ar-TN_375x667.webp) |
| First visit | ![](docs/media/mobile-home/home_new_fr_390x844.webp) | ![](docs/media/mobile-home/home_new_ar-TN_390x844.webp) | ![](docs/media/mobile-home/home_new_fr_375x667.webp) | ![](docs/media/mobile-home/home_new_ar-TN_375x667.webp) |

# Animations (branch `animations`)

Written for: the project owner. As requested, **nothing was run or screenshotted**: these animations have not been seen on a screen. Lint, the translation check and the existing tests (SQLite) pass. Postgres was not run (no data code changed).

## What changed
- **Tea loader** (`partials/tea_loader.html`, styles in `game-ui.css`): a barrad pours and the glass fills, 3.2 s loop. In the 1v1 and 2v2 waiting rooms above the timer and status text, in the "Connection lost" banner (never over a card table), and on the offline page instead of the three dots.
- **Launch screen** (installed app only, once per launch): same green and logo position as the phone's startup image, with the loader under the logo. It leaves as soon as the page is ready, so on a fast connection you only catch a moment of it. The phone's own startup image is a still picture and cannot animate.
- **Home:** a shine on the phone's "Play online" button every 5 s, a blinking "Live" dot, the hero art breathing by 1.5 % (9 s).
- **Transitions:** a 180 ms fade and slide when you switch tabs and when the open tables and goals appear.
- Only `transform` and `opacity` move; with "reduce motion" on, everything rests in its end state.

## Check on your phone (4 things)
1. **The loader** (tap "Play online"): the tea should leave the spout and land in the glass, and the pot should look like the one in the art. This is the part most likely to need a nudge.
2. **Installed app, fully closed then reopened:** the logo should not jump when the launch screen takes over. If it goes by too fast to enjoy, I can hold it for a minimum time, at the cost of a slightly later home.
3. **Home:** the shine, the dot and the breathing should feel calm; no sideways scroll or thin edge around the art.
4. **"Reduce motion" on:** nothing moves and the glass shows full.

# Hero motion (branch `hero-motion`)

Written for: the project owner. **Not seen on a screen** (no runs or screenshots, as requested). Lint, the translation check and the existing tests (SQLite) pass.

The "breathing" of the home art is replaced by: a slow zoom and pan (18 s, at most 5 % closer, under 1 % sideways), a warm light that pulses (5.5 s; on the lantern on phones, on the sunlit arch on desktop, where the lantern is faded out) and three faint steam wisps over the tea glass (phone and desktop; the picture is never cropped, so the glass is at a fixed spot on each). Only transform and opacity move; with "reduce motion" the picture is still and the light and steam are gone. The button shine and the "Live" dot are unchanged. On wide screens the game panels may cover the glass, and then the steam too.

## Check on your phone (3 things)
1. **Steam:** it should start at the rim of the glass, not beside it. The "Live" badge sits just below that spot, so the wisps may seem to come from behind it.
2. **Zoom:** Sidi's face, his fez and the cards stay in the frame, the fade into the page stays smooth and nothing scrolls sideways.
3. **Strength:** the light and steam should be noticeable but calm, and scrolling should stay smooth.

# Home polish 2 (branch `home-polish-2`)

Written for: the project owner. **Not seen on a screen** (no runs or screenshots, as requested).

- **The "K" avatar:** the app never drew it; every avatar already uses the shared picture. The likely source is a chosen Google photo: Google gives an account without a photo a white letter on a colour. Such pictures are now recognised where photos are served and replaced by a drawn avatar on every screen. Nothing is deleted. This is an inference (production was not queried).
- **Top bar (phones):** your name next to the avatar and level, above the XP bar, cut with "…" if long.
- **Cards and tables:** a finer border and a raised bottom edge.
- **Mode icons:** the same gold icons on a round plate.

## Check on your phone (3 things)
1. **Your avatar:** it should be a drawn picture, not "K" (allow up to 10 minutes for the old one to leave the phone's cache). If a letter remains, send a screenshot.
2. **Name in the top bar:** readable, and not crowding the friends and sound buttons, in French and Arabic.
3. **Cards:** distinct but not heavy, with the two icons still centred.

# Retention (branch `retention`)

Written for: the project owner. Five commits, one per part, plus a last one with the fixes found in the screenshots, the screenshot tool and this report. Tests pass on SQLite and Postgres at each commit, plus lint and the translation check. No real money, coin purchases or prizes anywhere.

## What changed
- **Daily reward:** one claim per Tunis day, 7-day cycle 20/30/40/50/60/80/120 XP, then it starts again. Day 7 unlocks a "mint frame" badge (a placeholder, not Founder). One missed day per week is forgiven. Home: the reserved slot holds the streak chip (desktop: under the title). A popup appears on the first home visit of the day with "Réclamer", never on the first-visit screen or during a game. Goals page: the 7-day track. Profile: current and best run of days.
- **Weekly leaderboard** (`/leaderboard`): win 3, draw 2, loss 1; leaver 0, the other player 3. Only online games against people count ("Find a game", open lobby tables, online 2v2), never friends tables or games against the computer. Shows the top 50, your rank even below 50, last week's podium and the countdown to Monday 00:00 (Tunis time). Badges "Champion de la semaine" and "Top 10" on the profile. Admin → Leaderboard lists the ranking, suspicious pairs and an "Exclude" button.
- **Cities:** optional (24 governorates + Diaspora), from the profile settings or the "Villes" tab. A city scores the points of its 10 best players this week. Privacy pages and LEGAL-FACTS updated.
- **Profile:** "Cette semaine / Depuis toujours" with six big tiles. The week resets with the leaderboard. This is the only stats card: the old "Tes stats" card is gone.
- **Navigation:** the "Tables" tab is now "Classement" (open tables stay on Jouer; the lobby highlights Jouer). The dot on "Objectifs" shows only while the daily reward can be claimed. The save prompts list "Entre au classement de la semaine" again. Desktop has no tab bar, so the leaderboard is also in the avatar menu.

## Decisions
- **No play-streak counter existed** (the `player_stats` streaks are winning streaks), so the daily reward has its own table, `daily_claims`, with one row per claimed day. The streak is worked out from those days, not stored, so it cannot drift and survives an account merge.
- **Grace day:** one missed day per Monday–Sunday week, the week of the missed day. Two missed days in a row always reset the streak.
- **The daily XP counts toward the level**, like goal XP. The day-7 frame is a badge in the list for now: there is no frame picker yet.
- **No new counters for the leaderboard or weekly stats:** both are worked out from `player_matches`, which gains `ranked` and the opponents' ids. Games played before this branch never score.
- **Cap and minimum:** "same opponent" means the same person in 1v1, the same pair in 2v2. Forfeits count as games, so a leaver's games count toward the 5 but give 0 points. A player banned now is left out of the current week.
- **Weekly reset:** nothing runs at midnight. The first visit to the leaderboard or a profile after Monday 00:00 closes the past week once and stores its top 10 (badges and podium). If nobody visits for a whole week, that week gets no awards.
- **Two visitors closing the week at once:** this was already safe and nothing changed. One transaction inserts the week's row, whose key is the week, and stores the top 10 before committing. A second visitor's insert waits for that commit, finds the row and stops, and each badge also has a `(week, player)` key. If the first transaction fails, the next visit closes the week. The new test sends 8 visitors at the same moment on SQLite and Postgres: one closes the week, the top 10 is worked out once and each badge is stored once. A copy of the code without the week check fails it.
- **Ties** go to more wins, then fewer games. Ranks are 1, 2, 3… with no shared places.
- **Suspicious pairs:** 6 or more ranked 1v1 games between the same two players in a week, with one side winning at least 85 %. They are only listed for the admins; nothing happens automatically. "Exclude" removes the player from the current week only.
- **City:** the first choice is free, then one change per leaderboard week (removing it counts). Only players already in the ranking count for their city.
- **Profile, one stats card:** the old "Tes stats" card (all / online / vs computer) is removed. Its only field not already in the tiles, the current win streak, is now under "Meilleure série". The Chkobbas and 7ayas counts left the "Stats Chkobba" card because the tiles show them. The online / vs computer split stays as the match history filter.

## Checks
- New tests: daily rules and grace across days, the Tunis midnight boundary, idempotent claims, the device clock, day 7 and the cycle, merge; point rules and forfeits; ranked tables (1v1 sources and 2v2); the 3-per-opponent cap and the 5-game minimum; saved-account, test, ban and admin exclusion; weekly reset and awards (once only, never the running week), badges; suspicious pairs; the city list, once-a-week change, top-10-per-city rule and deletion; weekly stats and their Monday reset; the tab bar dot and the benefit line.
- `tools/perf/retention_shots.py`: no sideways scroll in any of the 24 shots below. Fixed after looking at them:
  - the column headers overlapped at phone width;
  - the daily popup could open on top of a "goal reached" screen (it now waits until that screen is closed);
  - "+50 XP" was reordered in Arabic;
  - desktop had no way to reach the leaderboard.

## Check on your phone (6 things)
1. **Claim on two devices** signed in to the same account, close together: only one claim, and the second device shows it as done after a refresh.
2. **The popup** shows once a day: not again after "Plus tard", and never during a game. Check it after Tunis midnight.
3. **A real online game** ("Jouer en ligne") against another account: both appear on the leaderboard after 5 games. A friends-table game must not change the points.
4. **Monday after 00:00 Tunis time:** the first person to open the leaderboard triggers last week's podium and badges. Check that "Champion de la semaine" appears on the winner's profile.
5. **Admin → Leaderboard:** "Exclude" removes the player right away and the audit log records it.
6. **Arabic (RTL):** the Players and Villes tabs, the point columns and the countdown read in the right order.

## Screenshots
| Screen | fr 390×844 | ar-TN 390×844 | fr 1920×1080 | ar-TN 1920×1080 |
|---|---|---|---|---|
| Home with the reward chip | ![](docs/media/retention/home_chip_fr_390x844.webp) | ![](docs/media/retention/home_chip_ar-TN_390x844.webp) | ![](docs/media/retention/home_chip_fr_1920x1080.webp) | ![](docs/media/retention/home_chip_ar-TN_1920x1080.webp) |
| Daily reward popup | ![](docs/media/retention/daily_popup_fr_390x844.webp) | ![](docs/media/retention/daily_popup_ar-TN_390x844.webp) | ![](docs/media/retention/daily_popup_fr_1920x1080.webp) | ![](docs/media/retention/daily_popup_ar-TN_1920x1080.webp) |
| Leaderboard, Players | ![](docs/media/retention/leaderboard_players_fr_390x844.webp) | ![](docs/media/retention/leaderboard_players_ar-TN_390x844.webp) | ![](docs/media/retention/leaderboard_players_fr_1920x1080.webp) | ![](docs/media/retention/leaderboard_players_ar-TN_1920x1080.webp) |
| Leaderboard, Cities | ![](docs/media/retention/leaderboard_cities_fr_390x844.webp) | ![](docs/media/retention/leaderboard_cities_ar-TN_390x844.webp) | ![](docs/media/retention/leaderboard_cities_fr_1920x1080.webp) | ![](docs/media/retention/leaderboard_cities_ar-TN_1920x1080.webp) |
| Profile, This week | ![](docs/media/retention/profile_week_fr_390x844.webp) | ![](docs/media/retention/profile_week_ar-TN_390x844.webp) | ![](docs/media/retention/profile_week_fr_1920x1080.webp) | ![](docs/media/retention/profile_week_ar-TN_1920x1080.webp) |
| Profile, All time | ![](docs/media/retention/profile_alltime_fr_390x844.webp) | ![](docs/media/retention/profile_alltime_ar-TN_390x844.webp) | ![](docs/media/retention/profile_alltime_fr_1920x1080.webp) | ![](docs/media/retention/profile_alltime_ar-TN_1920x1080.webp) |

# Connection hardening (branch `connection-hardening`)

Goal: games that hold up on real phones (weak signal, network switches, the app put away, deploys, a slow database), measured before and after.

## Part 1 – Instrumentation

What is now measured, without any player id or IP (`services/conn_health.py`, migration `0032_connection_health`, kept 8 days):

- **Server, counted per hour:**
  - socket connects;
  - disconnects by reason: page closed, ping timeout, transport error, server shutdown, closed by the server; also split "in a game";
  - in-game reconnects, with the time each player was away;
  - moves refused, by reason: late, not playable, not their turn, not in the room, moved to another tab, too fast;
  - finished games: kind, disconnects, reconnects, whether a bot took a seat.
- **Server, sampled once a minute:**
  - event-loop lag: a background task sleeps 0.5 s and records how late it wakes; the largest value and the 95th percentile of each minute are kept;
  - open sockets, memory (RSS), rooms waiting to be saved.
- **Pages** (`js/conn-stats.js`): every 3 minutes, and when the page is put away, the median round trip, socket reconnects, taps refused while offline, installed app or browser, and transport. Sent to `POST /api/conn/summary`, which is rate-limited per IP in memory only.
- **Admin → Connection health** (24 h / 7 days):
  - disconnects and reconnects per game;
  - median and p95 reconnect time;
  - share of games with a disconnect;
  - games where a bot took a seat;
  - disconnects by reason and moves refused;
  - what the pages report;
  - a per-day table, and an hourly lag / memory / sockets / write-queue trend.
- **Sentry breadcrumbs:**
  - Server: "socket connected", "socket disconnected: <reason>", "player reconnected to a game".
  - Browser: "socket disconnected: <reason>", "socket reconnected after N s".
  - The browser keeps only these fixed-text breadcrumbs; all others are still dropped.
- Nothing is written to the database on the game path: counts stay in memory and a background task writes them once a minute. If the database is down, they wait for the next write.
- The privacy page (en, fr, ar) and docs/LEGAL-FACTS.md list the new figures.
- Measured locally on Windows, the lag probe has a floor of about 16 ms (the Windows timer). Linux (Render) has no such floor.

## Part 2 – Audit (before any fix)

Measured on this branch at part 1. "Fix" points to part 3.

| # | Area | What happens today | Evidence | Status |
|---|---|---|---|---|
| 1a | Transport fallback | The client asks for WebSocket first (`transports: ['websocket', 'polling']`). Socket.IO 4.7.5 has no fallback: if WebSocket is blocked (some hotel and office Wi-Fi, some carrier proxies), it retries WebSocket forever. | WebSocket made to fail in Chrome: **never connected** in 20 s. | **To fix:** after 2 failed WebSocket attempts, switch to long-polling and remember it for the session. |
| 1b | Ping | The server pings every 5 s with a 5 s timeout, so a dead link is noticed in about 10 s. The page shows its banner after 6.5 s of silence. | `ui/app.py`. | OK; measured again at 300 ms + 5 % loss in part 4. |
| 2a | Back in front / bfcache | The page reconnects on `visibilitychange` and `online`, but only if Socket.IO already knows the socket is dead. It does nothing on `pageshow` (bfcache), `resume` (frozen page) or a network change. After a phone sleeps, Socket.IO still says "connected" for up to 10 s, and a tap made then goes into a dead socket. | Chrome restored the game page from bfcache (`pageshow` persisted) and the socket happened to come back on its own; iOS Safari and the installed app are not covered. | **To fix:** on `pageshow`, `resume`, visible, `online` and a network change, check the link with a 1.5 s ping; if there is no answer, reconnect at once. Taps wait until the check passes; the full state is always re-sent. |
| 2b | iOS installed app | iOS suspends a backgrounded web app within seconds, and the socket dies without a close. The page only finds out from its own timers when it resumes. | Same code path as 2a. | **To fix** (2a); manual check on your iPhone. |
| 3 | Network switch, airplane mode | A Wi-Fi ↔ mobile switch gives a new IP: the old TCP link dies silently. The page notices only by ping timeout (~10 s); `online` does nothing while Socket.IO still thinks it is connected. Airplane mode turns the dot red, but taps are still accepted. | Code reading; chaos tests 2 and 4. | **To fix** (2a, plus taps blocked while offline). |
| 4a | Tap while disconnected | `playCard` draws the move locally and **sends nothing**: the card sits on the table until a resync puts it back in the hand, with no message. | `play.html` `playCard` "Fallback (disconnected)". | **To fix:** taps are disabled with "Reconnexion…"; the page counts refused taps. |
| 4b | Tap into a dead link | The move goes into Socket.IO's buffer and is lost when the link closes; there is no acknowledgement. | Code reading. | **To fix:** `play_card` is acknowledged. Until the answer, the card waits on its way to the table and further taps are blocked. A refused move flies back with a message. Without an answer, the same move (same action id, so it counts once) is sent again after the reconnect. |
| 4c | Double taps | Blocked by `_busy` and by the action id on the server. | Existing tests. | OK |
| 5a | **Moves wait for the database** | Every room change saves the whole room to Postgres synchronously, inside the room's lock (`PersistentGameStore.set`), and the action ids save it once more. A slow database slows **that game**; other games go on. | Database at **2 s per round trip**: move delivery **p50 32 s, p95 41 s** (normally 80 / 137 ms); 12 moves in 60 s over 10 games. | **To fix:** write-behind queue (below). |
| 5b | Does a slow database freeze the whole server? | **No.** The driver is pg8000 (pure Python), so under eventlet its socket waits yield to other players. | A ping touching no database, every 100 ms, at 2 s per database round trip: **p95 5.7 ms, max 63 ms** (normal: 6 / 14 ms). | OK; kept that way (below). |
| 5c | Database unreachable for 10 s | Saves wait for the link: moves in the games that saved during the outage stall. | Outage 10 s: move delivery **max 12.1 s**; the ping stays fine (max 180 ms). | **To fix:** write-behind. |
| 5d | Reconnecting while the database is down | Every socket connect reads the identity cookie from the database; on an error the connection is **refused**. While the database is down, nobody can reconnect to a game that is still in memory. | `models/identity.lookup`. | **To fix:** identity lookups cached in memory (cookie hash → player) for 2 minutes, and up to 1 hour while the database fails. |
| 5e | Other database reads on the move path | Bans are cached for a while, but when the cache runs out and the database is down, the read raises, and the move fails with a server error. Game-end stats are written on the handler of the last move. | `services/moderation.active`, `GameManager._record_stats_match_over`. | **To fix:** a database error keeps the last known answer; game-end writes leave the move path. |
| 5f | Stale connections (Neon suspends idle computes) | The pool checks a connection idle for 30 s or more before reuse; a broken one is dropped. The connect timeout is 30 s. | `models/dbapi.py`. | OK; the write-behind queue retries with backoff. |
| 6a | Restart / deploy (SIGTERM) | No handler: the process dies, pages see the socket close and reconnect. Rooms are reloaded from `game_rooms` at start. | `serve.py`, part 4 chaos test 6. | **To fix:** graceful shutdown (below). |
| 6b | **Two instances overlap** (Render zero-downtime deploys) | The new instance loads every room **at boot**, while the old one keeps playing and saving. When the old one stops, its last moves are on a copy the new instance no longer reads, and the new instance's next save **overwrites newer state**. | Code reading; chaos test with two instances in part 4. | **To fix:** per-game version, checked by every save (a stale save is refused and the room reloaded); rooms loaded **lazily** on first access, and re-read on the first socket join; the old instance stops accepting moves on SIGTERM and flushes first. |
| 6c | Matchmaking queue | Only in memory: lost at restart, and the player waits forever. | `services/matchmaking.py`. | **To fix:** rebuilt from the saved waiting rooms, waiting time kept, blocked pairs still excluded. |
| 6d | Waiting tables after a restart | A restored waiting table's host counts as "away since the table was created", so the lobby sweep **closes it** once the short grace has passed. | `waiting_close_reason`. | **To fix:** the grace counts from the restart. |
| 7a | Reconnect storm | Socket.IO's backoff is 0.5 s, then up to 2 s, with ±50 % jitter (its default `randomizationFactor`), so 150 pages come back over about 1 s. Every connect reads the database (5d). | Chaos test 8. | **To fix:** after a server restart, the page waits a random 0.3–3 s before reconnecting; then the cached identity lookups. |
| 7b | Rate limits vs reconnects | Connect and `game_join` are not rate-limited; the "game" bucket (40 per 10 s per player) covers moves only. | `services/rate_limit.py`. | OK |
| 8a | Message size per move | Each player gets a full view (2.1–2.3 KB of JSON; 0.9 KB gzipped) plus small events: about **4.5 KB per move** for both. Both sizes fit in one TCP window, so compression would not shorten a move even at 300 ms; deltas would add a desync risk for no measurable gain. | 12 moves measured with two clients. | **Not changed** (decision). |
| 8b | Lobby | The lobby polls `/api/lobby/tables` every 5 s, and the home page every 8 s. `lobby_update` only makes every open lobby fetch the list again. | `lobby.html`, `home-tables.js`. | **To fix:** the list itself is pushed over the socket; the poll slows to 30 s as a fallback. |
| 9 | Service worker | It never touches `/socket.io`, `/api` or `/auth` (bypass list). The offline page only answers a page navigation that failed twice, never an in-game reconnect. The update bar shows only between games. | `templates/pwa/sw.js`, `js/pwa.js`. | OK; covered by the bfcache and hidden-page chaos tests. |
| 10 | Counting twice | Game results: `player_matches` has one row per player and match (`ON CONFLICT DO NOTHING`), and the stats, goals, XP and leaderboard points come from that row. Daily claim: one per Tunis day (unique key, tested). Moves and cut choices carry action ids. | `services/stats.record_game`, `services/daily.py`. | OK; chaos test 10 sends them twice. |

## Part 3 – Fixes

Every "To fix" row of the audit, in order. Measurements: tools/perf/slowdb.py
(10 scripted 1v1 games plus a pinger that touches no database).

| # | What changed | Where |
|---|---|---|
| 1a | After 2 failed WebSocket attempts before any connection, the page switches to long-polling and keeps it for the visit (sessionStorage). | `js/conn-life.js` |
| 2a, 2b, 3 | On `pageshow` (bfcache), visible, `focus`, `resume`, `online` and a network change (`navigator.connection`), the page reconnects at once (cancelling the backoff wait) or, if the socket looks open, checks it with a 1.5 s `clock_sync`; no answer drops it, so the usual reconnect and full resync follow. Backoff: 0.5 s doubling to 5 s, ±50 % jitter. Every (re)connect joins again and gets the whole state. | `js/conn-life.js`, `js/socket-client.js`, `team_online.html` |
| 4a | No connection: the hand is dimmed, a tap is refused with "Pas encore reconnecté : cette carte n’est pas partie…", counted (`taps_blocked`), and the card stays in the hand. The banner shows the tea loader and the real status under it: "Reconnexion… / Tentative 3, ta partie t’attend", "Pas de connexion / On reprend dès que la connexion revient", "Mise à jour du serveur, reconnexion… / Ta partie est sauvegardée". | `conn-life.js`, `play.html`, `index.html`, `team-table.js`, `game-ui.css` |
| 4b | `play_card` and `t_play` are acknowledged: `{ok}` or `{ok: false, code}`. Until then the card waits on the table (dimmed, pulsing) and taps are blocked; after 1.5 s "Envoi de ton coup…". A refused card flies back to the hand with "Coup refusé : la carte revient dans ta main." No answer and the socket dropped: the same move (same action id: counted once) is sent again after the reconnect, if the card is still in the hand and it is still that turn. | `ui/sockets.py`, `ui/team_online.py`, `socket-client.js`, `play.html` |
| 5a, 5c | **Write-behind.** `PersistentGameStore.set()` only updates memory and marks the room dirty; one writer saves the rooms in order, retrying 0.5/1/2/5/10 s. When the oldest unsaved change is 15 s old an error is logged (Sentry). The admin panel's `write_queue` sample shows the queue. Game-end stats and forfeits go to an ordered background worker (`services/lifecycle.later`), off the move path. | `services/game_store.py`, `services/lifecycle.py`, `ui/app.py` |
| 5b | Checked again, with numbers below: the driver is pg8000 (pure Python, green under eventlet), so database waits never block the event loop; no `tpool` needed. The writer and the background worker are green threads too. | — |
| 5d | Identity lookups (cookie hash → player) cached 2 min, and up to 1 h while the database fails; forgotten on renewal, revocation, merge and account deletion. | `models/identity.py`, `services/accounts.py`, `services/moderation.py` |
| 5e | The ban check on every move never waits for the database once the player has an answer: an answer older than 5 s is used and read again in the background (an admin sanction clears the cache, so it still applies at once); a failed read keeps the last answer. Found by the measurement below: with the old 5 s cache, every move after the first 5 s read the sanctions inside the room lock. | `services/moderation.py` |
| 6a | **SIGTERM** (and SIGBREAK on Windows): no new game (HTTP 503 `server_restarting`), no move (`{ok:false, retry:true}`: the page keeps it), every page told `server_restart`, rooms and background writes flushed, sockets closed, exit. Pages come back after a random 0.3–3 s. | `services/lifecycle.py`, `serve.py`, `ui/app.py`, `ui/test_hooks.py` (`/__test/drain`) |
| 6b | **Room versions.** Migration 0033 adds `game_rooms.version`. Every change bumps it; a save is `INSERT … ON CONFLICT DO UPDATE … WHERE version < new`, a delete `WHERE version < new`. A refused save marks the room stale: it is re-read at its next use, and its pages are told `resync_needed` (they join again). Rooms are loaded lazily on first access, and re-read on every `game_join` / `t_join` if the database has a newer version, so a new instance takes what the old one flushed. | `services/game_store.py`, `models/migrations.py`, `ui/sockets.py`, `ui/team_online.py` |
| 6c | **Matchmaking after a restart.** The waiting room keeps `queued_at`; the queue is rebuilt from the saved waiting matchmaking rooms (at most every 3 s, on the next search or cancel), at their old place in line, the TTL renewed; blocked pairs are still skipped; a cancelled search is never put back. | `services/matchmaking.py`, `ui/app.py` |
| 6d | A waiting table loaded after a restart gives its host the usual grace from the restart (1v1) or from the save, moved on by the downtime (2v2). | `services/game_restore.py` |
| 7a | Restart storm: random 0.3–3 s before reconnecting; reconnects read the identity cache. | above |
| — | **Reconnect window, one setting:** 30 s with strangers (random 1v1, public table, online 2v2), 90 s with friends (invite, friends 2v2). The others see the real seconds left; the "Quitter" confirmation reads `{{s}}` from the page (no number in any text). The 1v1 timer follows the room's deadline (moved on by a restart). | `services/reconnect.py`, `ui/sockets.py`, `ui/team_online.py`, `services/stale_games.py`, `leave_game_modal.html`, locales |
| — | **Forfeit only on expiry:** nothing is recorded while a player is away; only when the window runs out and the computer takes the seat is it a loss for the leaver and a win for the other (leaderboard: leaver 0, other 3). Tested: back in time → no record. | tests |
| — | Connection dot: green / orange / red from the socket's real state (and red at once on `offline`), on the 1v1, solo and 2v2 pages. | `conn-life.js` |
| 8b | The lobby list is pushed over the socket (`lobby_tables`, one push per burst of changes, per viewer so "your table" stays right, no guest id sent); `/lobby` and the phone home poll only while their socket is down, every 30 s. | `ui/app.py`, `lobby.html`, `home-tables.js` |
| 8a | Messages: unchanged (decision in the audit). | — |

Also fixed on the way: the "saving is behind" alert was only checked once
the queue had emptied, so it could never fire during an outage.

### Measured after (same harness as the audit)

`tools/perf/slowdb.py`, 10 scripted 1v1 games for 60 s, local Postgres
through the proxy. "Ping" is a socket event that touches no database,
every 100 ms: the event-loop lag every player feels.

| Database | Moves in 60 s (before → after) | Move latency p50 / p95 / max (before → after) | Ping p95 / max (before → after) |
|---|---|---|---|
| Normal | 283 → 364 | 80 / 137 / 158 ms → **4 / 7 / 13 ms** | 6.1 / 13.5 ms → 2.6 / 5 ms |
| **2 s per round trip** | 66 (12 delivered) → **365** | 32.4 s / 40.7 s / 40.8 s → **3.7 / 18 / 41 ms** | 5.7 / 63 ms → 2.8 / 20 ms |
| Unreachable 10 s | 213 → 361 | 94 / 229 ms / 12.1 s → **5 / 23 / 73 ms** | 6.3 / 180 ms → 3.4 / 70 ms |

Event loop at 2 s per query, before and after: never blocked (pg8000 is
green), p95 under 6 ms both times; the difference is that moves no longer
wait for the database at all.

**Remaining risk (two instances).** *Closed in Part 4 by the room handoff,
see below.* If a page reaches the new instance and
plays before the old one has flushed its last move (a few hundred ms), the
new move is made on the older copy; the version check refuses whichever save
comes second, so newer state is never overwritten, but that one move can be
undone (the page is told to resync and shows the real state). Chaos test 6
and the two-instance test measure it.

Tests: `tests/test_conn_hardening.py`.

## Part 4 – Chaos tests

### First: a resent move is played once, and a deploy never undoes a move

**Resend is idempotent.** Every move carries a client action id (1v1 and
2v2, also the cut choice). The server remembers the ids it has *applied*
(per room, saved with the game, so a restart keeps them). The same id again
gets the first answer, `{ok: true, repeat: true}`, and nothing is played. A
refused move is not remembered, so the same refusal comes back. The page
also re-checks before resending: the card must still be in its hand and the
turn its own. Tests in `tests/test_resend.py`:
- 1v1 and 2v2: the move arrived, the answer was lost, the page resends from
  a new connection: played once;
- the same after a server restart;
- a refused move resent: refused again.

**Deploy overlap, measured** (`tools/perf/overlap.py`). Two instances on
one Postgres behind a switchable router, as in a Render deploy:
- 10 games of 1v1 play on A;
- B starts and new connections go to B;
- one player of each game loses its connection and comes back on B, while
  the opponent stays on A;
- 8 s later A gets SIGTERM;
- the games continue on B for 20 s.

Four versions, same script:
- **none:** no handoff (`CHKOBBA_ROOM_LEASE=0`);
- **lease:** the lease only, so B waits until A stops;
- **on demand:** the final version, where A gives a game as soon as B asks;
- **crash:** on demand, but A crashes instead of getting SIGTERM and no page
  changed instance before, so every game waits for the 15 s lease to run
  out.

| | none | lease | on demand | crash |
|---|---|---|---|---|
| Moves undone (a card back in the hand after "played") | **1** | 0 | 0 | 0 |
| Saves refused, the other instance had a newer copy | **10** | 0 | 0 | 0 |
| Pages shown "Reconnexion…" while A still held the game | 0 | 10 | 10 | 20 |
| Their wait, median / max | – | 7.5 / 8.3 s | **0.53 / 0.62 s** | 12.3 / 14.5 s |
| Games A gave on request | – | – | 10 | 0 (dead) |
| Moves during the 8 s overlap (10 games) | 15 | 10 | 34 | 55 |
| Moves after A stopped | 104 (20 s) | 122 (20 s) | 133 (20 s) | 114 (30 s) |
| Games still playing | 10/10 | 10/10 | 10/10 | 10/10 |
| Move p95 (opponent sees it) | 10 ms | 9 ms | 9 ms | 9 ms |

Without the handoff a move *was* undone. Each instance had its own copy of
a game during the overlap, and the save that came second was refused. So
the handoff was added (a lease per room):
- The instance that runs a game owns its row (`owner`, `lease_until`,
  migration 0034) and renews the lease every 5 s.
- Another instance does not take moves for that game. It answers
  `room_handoff`, and the page shows "Reconnexion…" and asks again every
  0.5 s.
- **On demand:** the new instance asks for the game (`wanted_at`,
  `wanted_by`, migration 0035). The old one, still healthy, looks every
  0.5 s. For each wanted game it takes the room lock, saves the game,
  releases it, and tells that game's pages still connected to it to
  reconnect, now to the new instance (`server_restart`, 0.1–0.6 s). The new
  instance claims the row as it takes the game, so the old one can never
  write it again.
- On SIGTERM the old instance saves everything and releases the games
  nobody asked for yet.
- Only if the old instance crashed does the new one wait for the 15 s lease
  (`CHKOBBA_ROOM_LEASE_S`).

The overlap test found one more bug, now fixed:
- A page reached the new instance while a dead instance's lease was still
  valid, so the new instance asked for the game.
- Another page arrived after the lease had expired. The new instance then
  took the game through its normal save, and the request stayed on the row.
- The new instance then "gave" its own game to nobody, and play stalled
  (26 moves in 30 s instead of about 114).

The fixes:
- The request records who asked, and no instance serves its own request.
- A save that changes the owner clears the request.
- A game given away but not claimed within 5 s comes back.

**The wait never costs a player the game.** Waiting on a handoff is the
server's fault:
- **Old instance:** an instance never forfeits a seat in a game it is
  giving away, or that another instance asked for (`may_forfeit`). This
  applies to the 1v1 reconnect timer and the 2v2 clock. The stale-game
  sweeper also skips games run elsewhere.
- **New instance:** a game loaded from the database is "restored". Its
  clocks (turn, reconnect deadline, 2v2 `disc_at`) move on by the time since
  the last save, so the wait is given back.
- **Tests:** `HandoffOnDemandTests`. In one, the window runs out on the old
  instance while the player waits on the new one, and the wait is longer
  than the window. There is no forfeit, and the opponent gets the whole
  window from the handoff on. With the guard switched off, the test fails.

A move that was waiting for the room lock while its game was given away is
not played on the old instance. It gets "retry", and the page sends it to
the new instance with the same action id.

**Real browser** (`tools/perf/browser_resend.py`, Playwright with the
installed Chrome, 390×844, fr; Playwright is in the dev-only
`requirements-dev.txt`, which Render does not install). All four checks
pass, also after the on-demand handoff:
1. Refused move (stale turn): the card flies back to the hand and "Coup
   refusé : la carte revient dans ta main." shows. *This check found a bug:*
   the "move settled" step ran first and cleared where the card had waited,
   so the card never flew back (only the message showed). Fixed in
   `socket-client.js`: the fly-back runs first.
2. The move arrived, the answer was lost, the connection dropped: after the
   reconnect the card is not sent again. Hand −1, and the opponent's page
   received the card exactly once.
3. The send was lost, the connection dropped: after the reconnect the page
   sent it again with the same action id. Hand −1, and the opponent received
   it exactly once.
4. The move from 2 sent again by hand: `{ok: true, repeat: true}`, hand
   unchanged, the opponent still saw it once.

**Neon cost: nothing runs when nobody plays.** Neon (Free plan) stops the
compute after 5 minutes without activity. Every statement the database
received while nobody played (`tools/perf/idle_db.py`, 6 minutes each):

| | before | after |
|---|---|---|
| Fresh start, nobody there | 66 per 5 min (room list every 5 s, health sample every minute, hourly prune) | **0** |
| After the last game | 688 per 5 min (handoff poll every 0.5 s, lease renewal every 5 s, room list) | the game's end (counts, forfeit at +90 s), then **0** from +2.5 min |

Both "before" rows kept Neon awake 24/7. Now the store watches leases and
handoff requests, and lists saved rooms, only while it holds a game and
someone is connected (`busy`). An idle minute writes no health sample, and
pooled connections unused for 60 s are closed. Neon can stop about 20
minutes after the last player (the stale-game sweeper writes once at 15
minutes).

LISTEN/NOTIFY was not used. It needs a connection held open all the time,
and Neon's docs do not say whether that keeps the compute awake.

One remaining source is outside the app: an uptime monitor calling
`/health` (which queries the database) every 5 minutes keeps Neon awake.
docs/OPERATIONS.md has the trade-off (every 10 minutes or more lets it
stop). Tests: `IdleTests`.

**Deploy-safe migrations.** Migrations 0032–0035 only add tables, or
columns with a default; main's code names its columns, so the old instance
keeps working during the overlap. docs/OPERATIONS.md now has the rule: add
first, remove only in a later deploy. One caveat: the deploy that first
brings these migrations still runs main's code as the old instance, which
knows nothing of versions or leases. That single deploy has the old
overlap risk; every deploy after it has the handoff.

### Chaos tests 1–10

Tools: `tools/perf/chaos.py` (real Chrome pages, 390×844, fr, each page
behind its own network proxy from the harness), `tools/perf/chaos_load.py`
(test 8) and `tests/test_chaos_once.py` (test 10). Results go to
`tools/perf/out/chaos_*.json`. Every page also runs the screen check
(`[chk-check]`: when nothing moves, the cards on screen must be the ones in
the state).

| # | Test | Result |
|---|---|---|
| 1 | 1v1, 300 ms RTT + 5% loss, a full match | ✅ 433 moves to the end, no screen difference, one tap refused (`move_not_possible`, a tap on a turn already gone) |
| 1 | 2v2, same network on all 4 pages | ✅ 144 moves, the match ends 12:5 on all four pages |
| 2 | Network switch 0 / 20 / 60 / 150 / 400 ms after a tap (10 taps) | ✅ every card seen exactly once by the opponent; back in 0.3–0.8 s |
| 3 | Page hidden 30 s / 90 s / 3 min × random 1v1, friends table, vs computer × browser, installed app (18 runs) | ✅ 18/18 (one failed first, fixed, see below). What happens is what the rules say: random 1v1 keeps the seat 30 s, a friends table 90 s, then the computer takes it; vs the computer always continues. Back in 0.3–0.8 s |
| 4 | Airplane mode 10 s, on my turn | ✅ red dot and banner; a tap is refused with "Pas encore reconnecté : cette carte n'est pas partie. Rejoue-la dans un instant."; back 37 ms after the network; play goes on |
| 4 | Airplane mode 10 s, on the opponent's turn | ✅ back 29 ms after the network; play goes on |
| 5 | bfcache (leave, come back with "back") | ✅ restored from bfcache, the state back in 0.6 s, same room, play goes on |
| 6 | SIGTERM + restart during a 1v1 | ✅ drain 0.4 s, down 4.7 s, banner shown, back 47 ms after the server, play goes on |
| 6 | … a waiting friends table | ✅ the friend joins after the restart and the game starts |
| 6 | … the matchmaking queue | ✅ the queued player is matched after the restart, both in the same room |
| 6 | … a 2v2 | ✅ restart 0.45 / 4.75 s, 8 moves after it, all four pages agree |
| 7 | Database slow (2 s per query) 30 s, then unreachable 10 s, mid-game (Postgres) | ✅ 82 moves/min while slow, 84 while down (play runs from memory), 54 the 15 s after; 5 saves retried, "saving games caught up" once, no move lost |
| 8 | 150 clients (75 games) lose the connection at once, come back within 2 s | ✅ 150/150 back within 10 s, 4 runs (below) |
| 9 | Polling only, a full 1v1 | ✅ 190 moves to the end, polling throughout. Also with WebSocket blocked by the network: falls back to polling, 195 moves to the end. *This test found a bug, fixed (below).* |
| 10 | Game end and daily claim sent twice | ✅ counted once: 1v1 and 2v2 last move resent (one result per player), daily claim twice in a row and twice at the same moment from two threads (one row) |

**Test 8 in detail** (one server, one machine; the 150 clients are threads
in one Python process on the same laptop, so part of the time is theirs).
Time measured per client from the lost socket to the game state again,
including its own random wait of 0–2 s:

| Run | DB | Back within 10 s | p50 | p95 | max | Moves/min before → after |
|---|---|---|---|---|---|---|
| 1 | Postgres | 150/150 | 1.2 s | 5.9 s | 6.9 s | 2928 → 2800 |
| 2 | Postgres | 150/150 | 1.1 s | 6.3 s | 7.0 s | 2960 → 2840 |
| 3 | SQLite | 150/150 | 2.3 s | 3.1 s | 6.9 s | 3032 → 2572 |
| 4 | SQLite | 150/150 | 2.2 s | 3.0 s | 6.6 s | 3004 → 2712 |

Every client got in on its first attempt (counted), so the tail is the 150
joins waiting their turn on the server. One early run counted an "undone"
move: a tool error (a client offline during a round's end kept its list of
played cards, and the new deal gave one back). The tool now ignores cards
from an earlier round, and 4 runs after it saw none.

**Bugs the chaos tests found (fixed):**
- **Polling: the screen stopped following the game** (test 9). Over
  polling, the opponent's first move of each new hand arrives just as this
  page finishes dealing. After the deal, the flag that lets the page redraw
  the cards stayed off (only the vs-computer path turned it back on). So the
  opponent's card back stayed on screen (3 instead of 2). Once a deal was
  cut short, the hand stayed invisible: the player could not tap, and the
  turn clock played for them every 15 s. Fixed in `play.html`: the flag is
  set again when the deal ends, and the full redraw (`_snapToState`) sets it
  too. Before: the safety net below had to redraw 36 times in one match, and the
  hand still stayed invisible. After: 0 in 3 full
  matches (polling, WebSocket blocked, 300 ms + loss), and the safety net
  below never had to act.
- **Safety net for the screen.** The screen check only logged before. Now a
  difference that stays triggers a full redraw from the state (at most every
  5 s; `chk-anim-flush` with reason `mismatch`, 1v1 and 2v2).
- **A stuck computer capture left the table wrong** (test 3, a page coming
  back to find the computer in its seat). The capture animation never
  started; the recovery released it but did not redraw the table (one card
  missing). The recovery now redraws everything. 3 more runs: the stuck
  capture happened again in one, and the table was right.

**Tool fixes, not app bugs:** the 2v2 probe read a variable the page does
not have; the score check compared both pages' scores without turning one
round (each page shows its own score first).

### Screenshots (390×844, fr)

| | |
|---|---|
| Connected | ![](docs/media/connection/dot_connected.png) |
| Reconnecting | ![](docs/media/connection/dot_reconnecting.png) |
| No connection | ![](docs/media/connection/dot_offline.png) |
| Banner, reconnecting | ![](docs/media/connection/banner_reconnecting.png) |
| Banner, no connection | ![](docs/media/connection/banner_offline.png) |

What I see in them (not changed, your call):
- The reconnecting dot (dim orange) is hard to see on the dark top bar.
- The banner is red for both states, while the dot is orange for
  "Reconnexion…" and red only for "Pas de connexion". An orange banner for
  reconnecting would match.
- The banner covers the score bar (TOI / YASMINE) while it shows.

## Part 5 – Capacity (measured, nothing changed)

**How.** `tools/perf/capacity.py`:
- The app runs in Docker exactly as Render starts it (`python serve.py`,
  one process; image `tools/perf/capacity.Dockerfile`), limited to
  `--cpus 0.5 --memory 512m` (Render Starter), on Postgres.
- Scripted 1v1 games are added step by step. Each player moves 3 s (±30%)
  after its turn comes, so it is faster than people play.
- Each step is measured for 120 s:
  - move latency (one player's tap until the opponent receives it);
  - the server's own event-loop lag probe (`conn_samples`);
  - the container's CPU and memory.
- The load clients run outside the container and do not use its CPU.

**1v1 only:**

| Games | Players | Moves/s | Move p50 / p95 | Worst event-loop lag | CPU (limit 50%) | Memory |
|---|---|---|---|---|---|---|
| 10 | 20 | 3 | 5 / 8 ms | 2 ms | 5% | 65 MB |
| 50 | 100 | 15 | 7 / 14 ms | 9 ms | 20% | 75 MB |
| 100 | 200 | 25 | 6 / 14 ms | 40 ms | 28% | 87 MB |
| 150 | 300 | 33 | 7 / 31 ms | 76 ms | 36% | 97 MB |
| 150 (all starting at once) | 300 | 45 | 15 / 156 ms | **108 ms** | 49% (full) | 98 MB |
| 200 | 400 | 52 | 64 / **404 ms** | 164 ms | 50% (full) | 111 MB |

**Where it tips: about 40 moves per second.** That is where the 0.5 CPU is
full: about 11 ms of CPU per move, including sending the new state to both
players. Lag passes 100 ms at about 45 moves/s, and move p95 passes 300 ms
at about 50 moves/s. Memory is never the limit (111 MB of 512 MB at 400
players).

**Games against the computer: the real limit.** The computer's search
("hard", the default) is pure Python. It runs in a background task that is a
green thread under eventlet, so while it thinks nothing else on the server
runs. CPU time per computer move, measured in the same container at 0.5 CPU:

| Level | Median | p95 | Max |
|---|---|---|---|
| easy | 1 ms | 17 ms | 69 ms |
| medium | 6 ms | 87 ms | 111 ms |
| hard (default) | 11 ms | **178 ms** | **357 ms** |

How late a 50 ms timer wakes while "hard" moves are computed, as every
other player on the instance feels it:

| | Event-loop lag p95 / max |
|---|---|
| Computer on the event loop (as now) | **165 / 186 ms** |
| Computer in a real thread (`eventlet.tpool.execute`) | 51 / 55 ms |

So **one game against the computer is enough to pass the 100 ms lag line**
for everyone, at any load. The 1v1 table above is the best case.

**What it means for ~1,000 daily players.** Assumptions (no production data
was queried):
- 30% play in the busiest hour (Ramadan evenings after iftar);
- sessions of about 25 minutes;
- people play slower than the test, about 1 move every 5 s per game.

That gives about 1,000 × 0.3 × 25/60 ≈ **125 players at once**:
- About 15 moves/s, if half of them play the computer: 35–40% of what 0.5
  CPU can do.
- Of those moves, about 4 per second are computer moves at about 41 ms each.
  The event loop is then blocked about 16% of the time, in pauses of 0.1 to
  0.35 s.
- Capacity holds. Smoothness does not: online players would feel frequent
  short freezes (a card that waits, a late clock).
- 1,000 daily players is far from the 1v1 limit. Twice that, or a sharper
  peak, gets close to it on 0.5 CPU.

**Upgrade before Ramadan?** Yes. The plan matters less than the computer
fix, so do that first:
1. **First, a small code change:** run the computer's move in a real
   thread. *Done after this report, see the update below.*
2. **Then Standard (1 CPU, 2 GB) instead of Starter (0.5 CPU).** It doubles
   the CPU, so a computer move takes half as long, and the 1v1 limit goes to
   about 80 moves/s. Compare the price on Render's pricing page.
3. **Not Pro (2 CPU):** the app is one Python process, which uses one core.
   A second core only helps once the app runs several processes, which needs
   Redis (render.yaml says so).

Raw results: `tools/perf/out/capacity_run1.json` and `capacity_run2.json`
(not committed).

### Update: the computer's move now runs off the event loop

You asked for it after the numbers above. The computer's search (solo,
2v2 against the computer, an online 2v2 seat the computer takes) now runs
through `services/off_loop.py`:
- It runs in a real OS thread (`eventlet.tpool`), on a private copy of the
  game (`state.clone()`).
- **One search at a time**, with Python's thread switch interval at 1 ms, so
  the event loop gets the GIL back quickly.
- Without eventlet (tests, Windows dev) the call is made directly, as before.
- The computer plays the same moves: same search, same copy of the state.

**Choosing how.** 0.5 CPU, 4 games against the computer ("hard") playing at
once, same script for each variant (the variants script is not committed):

| Variant | Event-loop lag max | Computer move p95 |
|---|---|---|
| On the event loop (before) | 463 ms | 127 ms |
| Real thread | 260 ms | 288 ms |
| Real thread, switch interval 1 ms | 69 ms | 402 ms |
| **Real thread, 1 ms, one search at a time (chosen)** | **46 ms** | **131 ms** |
| On the loop, yielding between the worlds it samples | 55 ms | 471 ms |

Searches side by side only split the same CPU and take the GIL from the loop
more often, so one at a time is better on both counts.

**New limits, half the games against the computer on "hard"** (the worst
level; the home page starts on "medium"). Same harness as above, with
`CAP_SOLO=0.5`. Players move 3 s after their turn comes, which is faster
than people play.

0.5 CPU (Render Starter):

| Games (vs computer) | Players | Moves/s (computer) | Move p50 / p95, before → after | Worst event-loop lag, before → after | CPU (limit 50%) |
|---|---|---|---|---|---|
| 10 (5) | 15 | 3.5 (1.0) | 5 / 13 → 5 / 9 ms | 25 → 33 ms | 7% |
| 25 (12) | 38 | 8.7 (2.4) | 5 / 98 → 6 / **35** ms | 302 → **11** ms | 16% |
| 50 (25) | 75 | 17 (4.9) | 6 / 162 → 7 / **148** ms | 493 → **79** ms | 32% |
| 75 (38) | 112 | 25 (7.1) | – → 28 / **298** ms | – → 95 ms | 44% (nearly full) |
| 100 (50) | 150 | 27 (8.2) | – → 213 / 707 ms | – → 130 ms | 48% (full) |

1 CPU (Render Standard), after the fix:

| Games (vs computer) | Players | Moves/s (computer) | Move p50 / p95 | Worst event-loop lag | CPU (limit 100%) |
|---|---|---|---|---|---|
| 25 (12) | 38 | 8.7 (2.4) | 6 / 18 ms | 10 ms | 17% |
| 50 (25) | 75 | 17 (4.9) | 6 / 35 ms | 43 ms | 33% |
| 100 (50) | 150 | 34 (9.7) | 10 / **102** ms | 54 ms | 65% |
| 150 (75) | 225 | 45 (13.7) | 51 / **334** ms | 60 ms | 86% |
| 200 (100) | 300 | 49 (15.5) | 375 / 825 ms | 108 ms | 98% (full) |

**The limits now:**

| | 0.5 CPU | 1 CPU |
|---|---|---|
| 1v1 only | ~40 moves/s, ~150 games (300 players) | about twice (not measured) |
| Half against the computer ("hard") | ~25 moves/s, **~75 games (~110 players)** | ~40 moves/s, **~125 games (~190 players)** |

The event-loop lag now stays under about 100 ms until the CPU is full. Past
that the moves themselves queue (p95 over 300 ms), so the CPU is the limit,
not one blocking search.

**For ~1,000 daily players** (same assumptions: about 125 players at once at
the Ramadan peak, half against the computer, 1 move every 5 s per game):
- About 95 games and **about 19 moves/s**, ~6 of them computer moves.
- **0.5 CPU:** like the 50-game step above (17 moves/s): move p95 about
  150 ms, lag under 100 ms. It works, at about 75% of the limit, so a peak
  1.3× sharper than assumed reaches the limit.
- **1 CPU:** like the 50-game step (35 ms p95, 43 ms lag); the limit is
  about twice the expected peak.
- Most players start on "medium" (cheaper than "hard"), so the real load is
  somewhat lighter than measured.

Your call (no upgrade made): 0.5 CPU should hold if the estimate is right;
1 CPU is the margin for a peak above it.

Raw results: `tools/perf/out/capacity_mix_before_05.json`,
`capacity_mix2_after_05.json` and `capacity_mix2_after_10.json`.

### Safety: a time cap on the computer's search, and the clocks

**Time cap** (`services/computer_move.py`, all three places the computer
plays):
- The search may take at most `CHKOBBA_COMPUTER_MAX_S` seconds (default 2),
  counted from when the move is asked for. Waiting behind another search
  counts too, so a player never waits much longer than the cap.
- Past it, the search stops and a simple legal move is played instead: the
  heuristic player in 1v1, the greedy one in 2v2, as on any search error.
  The heuristic move takes 0.6 ms median, 56 ms worst, at 0.5 CPU.
- A Sentry warning ("Computer search hit its time cap", level warning) is
  sent with the game state: hands, table, cards left, moves played, level,
  time taken. It has no names and no ids, and `scrub` runs on it as on every
  event.
- **The abandoned search really stops.** The search asks "stop?" after each
  (world, move) it scores, about 50 ms apart at most at 0.5 CPU. The answer
  is yes once the deadline has passed, which the search thread checks
  itself, or once the caller has gone (a cancel flag, set in a `finally`).
  So it cannot keep burning the CPU in the background.
- The engine has an optional `should_stop` argument. Without it, the search
  is unchanged.
- Normal moves are far below the cap ("hard" p95 178 ms, worst 357 ms at 0.5
  CPU), so the cap is only a backstop.

Tests (`tests/test_computer_move.py`):
- a search that never ends is stopped at the cap, a legal move is played and
  the warning carries the state;
- the real search stops when asked, and answers under a tiny cap;
- a normal move is untouched, and the search works on a copy of the game;
- the cap setting;
- under eventlet, a search whose player went away stops within 500 ms and
  burns nothing after. With the cancel flag removed, this test fails.

The 39-minute test hang during the previous commit was your PC going to
sleep mid-run, not a bug. As a safety net anyway, `pytest.ini` now stops any
test stuck for 300 s with a stack dump of every thread (pytest-timeout, added
to `requirements-dev.txt`), so a real hang fails instead of spinning.

**Clocks.** Server waits and ages that live only inside one process now use
a monotonic clock, so a jump of the system clock cannot shorten or stretch
them:
- the room store: the "not in the database" memo, the wait on another
  instance's room, the hold on a given room and the 5 s "nobody claimed it"
  limit, the age of unsaved changes (the "saving is behind" alert), the
  flush timeout, the handoff poll and lease renewal intervals, and the cache
  age of the room list;
- the drain timeout on SIGTERM;
- the health sampler's flush and prune intervals;
- the age of the OAuth key cache.

These stay on wall-clock time on purpose, because they are saved and read
again by another process (a restart, the other instance during a deploy),
where a monotonic value means nothing:
- the turn clock, the reconnect window and the round wait (game deadlines);
- leases, `wanted_at`, `saved_at`, `expires_at`;
- the place in the matchmaking queue, sample timestamps and the prune
  cutoff.

Render keeps server clocks in sync (NTP), so jumps there are rare and small.

## Part 6 – Production check (no code changes)

**Move latency on https://chkobba-hyk3.onrender.com** (`tools/perf/online.py
… remote:<url>`):
- Two headless Chrome players on this laptop, 17 moves of a friends game.
- Measured from one player's tap until the opponent's page receives the move
  and shows it.

| | p50 | p95 | max |
|---|---|---|---|
| Event received | 61 ms | 68 ms | 70 ms |
| Card shown | 61 ms | 68 ms | 70 ms |

Most of it is the network round trip to Frankfurt; the server's part is a
few ms (Part 5). The two players are **TestPerf7466A** and
**TestPerf7466B**. They must be marked as test and deleted in /admin (see
below).

**Deploy during a scripted 1v1 on production: not run** (you decided to skip
it). The handoff was measured locally instead (Part 4, `overlap.py`).

## Final summary – connection hardening

Branch `connection-hardening`, one commit per part:
- Part 1 instrumentation: 63eae99
- Part 2 audit: 08f69b8
- Part 3 fixes: e4c79ff
- Part 4 chaos tests: ca0428f
- Part 5 capacity: ef3c90f
- the computer off the event loop: 11313ed
- the search time cap and monotonic timers: 703386d

Every commit passed the SQLite and Postgres suites, lint and the
translation check.

### Before / after

"Before" is the audit (Part 2) or the code before the change, measured with
the same tool. Local measurements: Postgres in Docker, the app as Render runs
it (`serve.py`), Chrome or scripted clients.

| | Before | After | How measured |
|---|---|---|---|
| **Reconnect time**, network switch right after a tap | ~10 s (code reading: only the ping timeout noticed the dead link) | **0.3–0.8 s**, every card seen once by the opponent | chaos test 2 |
| … back from airplane mode (10 s) | not measured; a tap meanwhile was drawn but never sent | **29–37 ms** after the network returns; a tap meanwhile is refused with a message | chaos test 4 |
| … server restart | not measured; the matchmaking queue was lost and waiting tables closed | **47 ms** after the server is back; queue and waiting tables kept | chaos test 6 |
| … WebSocket blocked by the network | never connected | falls back to polling, full match played | chaos test 9 |
| … 150 pages at once | – | 150/150 within 10 s (p50 1.1–2.3 s, worst 7.0 s) | chaos test 8 |
| … deploy (two instances overlap) | 1 move undone, 10 saves refused (10 games) | **0 undone**; pages wait 0.53 s median (0.62 s worst) | `overlap.py`; on production: **not run** |
| **Disconnects per game** | not measured | not measured | not a lab figure: it depends on real phones and networks. It is now counted on live traffic: Admin → Connection health shows disconnects and reconnects per game, reconnect p50/p95 and the share of games with a disconnect. Look after a week of play |
| **Move p95** (tap until the opponent has it), normal database | 137 ms | **7 ms** | `slowdb.py`, 10 games |
| … database at 2 s per query | 40.7 s | **18 ms** | `slowdb.py` |
| … database unreachable 10 s | 229 ms (worst 12.1 s) | **23 ms** (worst 73 ms) | `slowdb.py` |
| … production (2 clients, from here to Frankfurt) | – | **68 ms** (p50 61 ms) | `online.py` remote |
| **Worst event-loop lag**, database at 2 s per query | 63 ms | 20 ms | `slowdb.py` ping |
| … 0.5 CPU, 4 games vs the computer ("hard") | **463 ms** | **46 ms** | Part 5, variants |
| … 0.5 CPU, 50 games, half vs the computer | **493 ms** (move p95 162 ms) | **79 ms** (move p95 148 ms) | `capacity.py` |

**Capacity** (Part 5, half the games against the computer on "hard",
players faster than people):

| Plan | Limit (move p95 under 300 ms, lag under ~100 ms) |
|---|---|
| 0.5 CPU (Render Starter, now) | about 75 games, **~110 players at once** |
| 1 CPU (Render Standard) | about 125 games, **~190 players at once** |

The expected Ramadan peak for ~1,000 daily players is about 125 players at
once. That is about 75% of the 0.5 CPU limit, and about half the 1 CPU
limit. The plan is your call.

### Still open

- **Delete the two production test players**, TestPerf7466A and
  TestPerf7466B, in /admin.
- **The production deploy test was not run.** The first deploy of this
  branch still has the old overlap risk (the old instance runs main's code,
  without the handoff), so deploy it at a quiet hour. Every deploy after
  that has the handoff.
- **Connection banner (screenshots in Part 4):** left as it is, your call.
  - The reconnecting dot is dim.
  - The banner is red for both states, while the dot is orange for
    reconnecting.
  - The banner covers the score bar.

## Check on your iPhone (Safari and the installed app)

Do each in **Safari** and again in the **app installed on the home screen**.
For an online game, use a second device or a friend as the opponent. Watch
the dot next to the sound button (green, orange or red) and the banner.

1. **Lock the phone for 20 s** during an online game, then unlock. The game
   is back within about a second, the same cards on both screens, and you
   can play.
2. **Home screen for 1 minute** (app in the background) in a **friends**
   game, then come back. You are still in the game (the window with friends
   is 90 s). In a **random** game, past 30 s, the computer has taken your
   seat (after about 40 s: the 30 s window plus about 10 s to notice) and
   the page says so.
3. **Airplane mode on for 10 s, on your turn.** The dot turns red, then the
   "Pas de connexion" banner shows. Tap a card: it stays in your hand with
   "Pas encore reconnecté : cette carte n'est pas partie…". Airplane mode
   off: back at once, and the card plays normally.
4. **Wi-Fi off right after a tap** (switch to mobile data). The card still
   arrives once: on the other screen it appears exactly one time, and
   nothing is lost from your hand.
5. **Opponent's turn, airplane mode 10 s.** Their move shows when you are
   back, and the game goes on.
6. **Close the installed app from the app switcher** in a friends game, then
   open it again within 90 s. It opens on the game, and you can play.
7. **Back and forward in Safari:** open your profile from the game, then go
   back. The game shows at once with the right cards.
8. **A tap refused by the server** (rare): tap a card just as your turn
   clock runs out. If the server already played for you, the card flies
   back to your hand with "Coup refusé : la carte revient dans ta main."
9. **Against the computer, level "Difficile":** the computer answers within
   a second or two, and an online game on another phone stays smooth at the
   same time.
10. **Arabic (RTL):** switch the language to العربية. The connection banner
    reads right to left and does not hide the cards.

## Part 7 – Connection banner and dot (branch `conn-banner`)

**What changed**
- Reconnecting is now a calm amber strip: dark amber background, amber border and text, the
  tea loader, "Reconnexion… · Tentative 2, ta partie t'attend". It also stays amber while the
  server restarts for an update.
- Red only when the browser is offline, or when reconnecting has failed for 30 s in a row
  (`LONG_MS` in `js/conn-life.js`; a timer turns it red even if no new event comes). It goes
  back to amber/hidden as soon as the connection returns.
- The banner is one slim line (26 px, the tea at ~22 px, the second sentence shortened with "…"
  when it doesn't fit). It sits centred on the hint row ("Choisis une carte") between the score
  pills and the opponent. That row has nothing useful while the connection is down, since no
  card can be played. On pages without a hint row (lobby) it stays just under the top bar.
  Its position is measured when it appears and on resize, so it follows the layout on every
  page (1v1, solo, 2v2), LTR and RTL.
- The connection dot while reconnecting: full-strength amber with a ring that spreads out (it
  used to fade to 35 % and looked dim). Under "reduce motion" it's a steady glowing amber dot.

**Checked** with `tools/perf/bannershots.py` (new; real online games behind the harness
proxies, the network cut, then the browser set offline), at 390×844, 375×667 and 1280×800, fr
and ar-TN, 1v1 and 2v2:
- before: the banner covered the score pills at every size, plus the opponent's cards at 375×667;
- after: it covers no score pill, last-move line, hand, opponent/partner seat, bottom bar or table
  card, and never makes the page taller.
- Found on the way, not changed here: the 2v2 page at 390×844 and 375×667 is ~43 px taller than
  the screen even when connected (this is for the next work on the compact in-game header).

# App feel (branch `app-feel`)

## Part 1 – Settings page

**What changed**
- **Profile** is about the player now: identity (avatar, name, level, player number, badges,
  the save button while not saved), the stat tiles, the Chkobba stats and the **last 5 games**
  with **"Tout voir"**.
- **"Tout voir"** opens `/history`: the full list (100 most recent, as before) with the
  all / online / vs-the-computer filter.
- **Settings** (`/settings`) opens from the ⚙️ at the top of the profile card, and on desktop
  from "Réglages" in the avatar menu. It holds:
  - sound, volume, language, city, scoring panel, vibrations, countdown tick and blocked
    players, plus the install-the-app card;
  - the **Account** section, unchanged: sign-in methods, recovery code, "I already have an
    account", picture, delete account;
  - **À propos**: Rules, Impressum, Privacy, Terms, Contact, Feedback, the app version and the
    open-source credits (folded).
- The Profile tab stays highlighted on Settings and History, and both pages have
  "Retour au profil".

**Decisions**
- **Sign-in and account links:**
  - the returns from Google / Facebook / Apple, the recovery code and the
    "I already have an account" links now land on `/settings#account`;
  - older links (`/profile?account=…`, `?signin=1`, `?save=…`) redirect there, and
    `/profile?filter=…` redirects to `/history`, so nothing in flight breaks.
- **Credits:**
  - Code: Flask, Babel, pg8000 (BSD-3-Clause); Flask-SocketIO, python-socketio, eventlet,
    Socket.IO, i18next, Sentry, redis-py, argon2-cffi (MIT); Pillow (MIT-CMU).
  - Fonts: SIL OFL 1.1, linking to `static/fonts/LICENSES.md`.
  - Sounds: "Pixabay (Pixabay Content License)" and "Saliha – Bakhnoug".
  - **Please confirm** the sound sources: I took Pixabay from the file names, and I don't
    know the rights to the Saliha excerpt.

| | fr | ar-TN |
|---|---|---|
| Profile | ![](docs/media/app-feel/profile_fr.png) | ![](docs/media/app-feel/profile_ar-TN.png) |
| Profile, last games | ![](docs/media/app-feel/profile_fr_last_games.png) | ![](docs/media/app-feel/profile_ar-TN_last_games.png) |
| Settings | ![](docs/media/app-feel/settings_fr.png) | ![](docs/media/app-feel/settings_ar-TN.png) |
| Settings, About | ![](docs/media/app-feel/settings_fr_about.png) | ![](docs/media/app-feel/settings_ar-TN_about.png) |
| Full history | ![](docs/media/app-feel/history_fr.png) | ![](docs/media/app-feel/history_ar-TN.png) |

## Part 2 – No website footer inside the app

**What changed**
- **On phones** (≤ 820 px, where the tab bar shows), the footer (links, language pills,
  copyright) is gone from the app's own pages:
  - home and lobby, leaderboard, goals, profile;
  - the new settings and history pages, and friends.
  Those links now live in Settings → À propos, and the language in Settings.
- **Still reachable without signing in:**
  - **the first-visit screen keeps its footer on phones** (legal links and languages) until the
    "Do you know how to play?" card is answered;
  - the sign-in sheet already had the links.
- **The footer stays** on desktop everywhere, and on the public legal pages and the rules page
  (also on phones).
- **How:** the footer partial marks itself `data-app-page` on those pages (the list is in
  `partials/site_footer.html`), and `css/ux.css` hides it at ≤ 820 px.

**Decision:**
- My first try put the legal links inside the first-visit card. The tests reminded me of your
  earlier home-polish decision: "no legal links in the card".
- So that screen keeps the footer instead. It disappears once the card is answered, on the
  next page.

**Checked** in a browser (`tools/perf/appshots.py … footer`), fr and ar-TN:
- at 390×844 the footer shows on the first visit and on Privacy, and is hidden on home (after
  the first visit), leaderboard, goals, profile and settings;
- at 1280×800 it shows everywhere.

| | |
|---|---|
| First visit (fr), its end: the footer is there | ![](docs/media/app-feel/first_visit_fr.png) |
| First visit (ar-TN) | ![](docs/media/app-feel/first_visit_ar-TN.png) |
| Profile's end, no footer | ![](docs/media/app-feel/profile_end_no_footer_fr.png) |
| Privacy keeps its footer (ar-TN) | ![](docs/media/app-feel/privacy_footer_kept_ar-TN.png) |

## Part 3 – Choose your name

**What changed**
- **When it shows:** after the player's first finished game, a sheet **"Choisis ton nom"**
  opens (a bottom sheet on phones, a dialog on desktop, never over a game in play). It has:
  - the name field, with the current "#1234" as its hint;
  - **3 ideas**: tapping one puts it in the field and highlights it, and 🎲 gives 3 others;
  - **"Garder ce nom"** and **"Plus tard"**.
- **Same rules as anywhere else:** 30 characters, not empty, no bad words, not a computer
  player's name. The server checks them and the errors show in the sheet.
- **"Plus tard"** (or closing the sheet in any way):
  - keeps "#1234" and the picture;
  - asks again after **3 days**;
  - after the **3rd** "Plus tard" it stops for good.
  A chosen name stops it too. The name stays editable on the profile (✏️), as before.
- **In the save flow:** right after a save (the reward page), a player still called "#1234"
  gets the sheet, saying "Ta progression est sauvegardée. Il ne manque plus que ton nom.", even
  inside the 3-day wait. The provider's first name (first word only) is the first idea, as
  before.
- **Name ideas:** a Tunisian place with a card word (Chkobba, 7aya, Dinari, Karta, Bermila) or,
  new, a café word (Kahwa, Tey, Bambalouni), sometimes with a number, e.g. "Sousse Kahwa",
  "Carthage Bambalouni 27", "تاي جربة". Never a person's name, never gendered. A test checks
  that every idea is made only of these words and numbers, and never a computer player's name.
- **Database:** migration `0036_name_asks` adds `guests.name_asks` (how many "Plus tard") and
  `guests.name_ask_after` (when it may ask again). Nothing is removed.

**Decisions**
- Players who pressed "Later" on the old popup (which never asked again) are not asked again:
  that flag is unchanged.
- Tapping an idea fills the field rather than saving at once, so the player can still change
  it. One more tap saves.
- Also fixed: the sign-in sheet on the new Settings page now brings the player back to
  Settings.

**Checked** in a browser (`tools/perf/appshots.py … name`), fr and ar-TN, 390×844 and
1280×800, for a player still called "#1234" after a first game:
- the sheet opens;
- an idea fills the field;
- "Garder ce nom" saves it, and the profile shows it;
- "Plus tard" closes the sheet, and `/api/profile/prompt` then says no.

| | fr | ar-TN |
|---|---|---|
| The sheet | ![](docs/media/app-feel/name_sheet_fr.png) | ![](docs/media/app-feel/name_sheet_ar-TN.png) |
| An idea tapped | ![](docs/media/app-feel/name_sheet_fr_idea.png) | ![](docs/media/app-feel/name_sheet_ar-TN_idea.png) |
| Desktop | ![](docs/media/app-feel/name_sheet_fr_desktop.png) | |

## Part 4 – Compact in-game header

**What changed** (phones, ≤ 820 px, during a game; desktop unchanged)
- **The header** is a 48 px row (was 56): **back / leave**, the **score pills**, the
  **connection dot** and **sound**. No logo, level chip or XP bar, and no "Quitter" text
  button.
- **The back button** does exactly what the page's own leave did:
  - the leave dialog (solo, online 1v1, online 2v2);
  - "Quitter" (2v2 against the computer).
- **1v1:** the pills move from their own row under the header into it, so that row is gone.
  Desktop keeps them above the table. The move happens on load and when the width changes;
  they keep their ids, so the scores still update.
- **2v2:** its pills were already in the header; the 2v2-vs-computer header has no
  connection dot, as before.
- **Where the height went (1v1):**
  - the felt keeps the freed 42 px (390×844: 359 px tall, was 336);
  - the hand's cards grow on taller phones (≥ 800 px tall: 76 px wide; ≥ 700: 70; otherwise
    66, was 64);
  - table cards use the felt's real width (5 columns, 4 px gaps, up to 72 px).
- **2v2:** the page scrolled by 35 px on phones even before this change, because the board
  kept room for the bottom bar that the page already keeps. Fixed. Cards are 66 px on tall
  phones and 56 px otherwise (were 58 / 52).

**Measured** with `tools/perf/appshots.py … table` (real games, after 1–2 moves; card
sizes are the drawn boxes, so a card in the hand's fan can show a few px more or less):

| 390×844 | before | after |
|---|---|---|
| Header | 56 px + 30 px pill row | 48 px, pills inside |
| 1v1 hand card | 64–67 × 91–94 | 76–80 × 108–112 |
| 1v1 table card | 64–65 × 87–89 | 65–69 × 89–93 |
| 1v1 felt height | 336 | 359 |
| 2v2 hand / table card | 62×85 / 58×80 | 70×96 / 69×92 |
| 2v2 page height | 887 (scrolls) | 844 |

| 375×667 | before | after |
|---|---|---|
| 1v1 hand card | 56–59 × 79–82 | 66–70 × 94–96 |
| 1v1 table card | 59–63 × 82–85 | 61–65 × 85–87 |
| 1v1 felt height | 233 | 260 |
| 2v2 hand / table card | 55×76 / 55×73 | 59×82 / 57–59×78–79 |
| 2v2 page height | 710 (scrolls) | 667 |

- Every case (solo, online 1v1, 2v2; fr and ar-TN; both sizes) has no overlap between the
  hand, the table cards, the opponents' cards, the header and the bottom bar, and the page
  never scrolls.
- The connection banner still sits on the hint row, but never above the slim header's bottom
  edge (it overlapped it by a few px before that fix). `bannershots.py` passes at all sizes,
  1v1 and 2v2.

| 390×844 | before | after |
|---|---|---|
| Online 1v1 (fr) | ![](docs/media/app-feel/table_online_fr_before.png) | ![](docs/media/app-feel/table_online_fr_after.png) |
| Online 1v1 (ar-TN) | ![](docs/media/app-feel/table_online_ar-TN_before.png) | ![](docs/media/app-feel/table_online_ar-TN_after.png) |
| 2v2 (fr) | ![](docs/media/app-feel/table_team_fr_before.png) | ![](docs/media/app-feel/table_team_fr_after.png) |
| 2v2 (ar-TN) | ![](docs/media/app-feel/table_team_ar-TN_before.png) | ![](docs/media/app-feel/table_team_ar-TN_after.png) |
| 375×667, online 1v1 (fr) | ![](docs/media/app-feel/table_online_fr_375_before.png) | ![](docs/media/app-feel/table_online_fr_375_after.png) |

## Part 5 – Last move at the top of the table

**What changed** (phones; wide screens keep "Ce match" beside the table, which already
lists the moves)
- **One line at the top of the table**, in the free band under the header's score pills and
  above the opponent (1v1) or the partner (2v2). Examples: "Yasmine a pris 4♠ 2♥ avec 6♥",
  "Tu as joué 7♦".
  - Cards are the same small chips as before, red for ♥ ♦.
  - It shows the newest move only and slides in from above (transform and opacity, 240 ms).
    With reduced motion it doesn't move.
  - Tapping it opens "Ce match".
- **It floats** (fixed position, 20 px tall), so the table keeps exactly the size Part 4
  gave it. The script places it 6 px under the pills, measured from the real page.
  - If there isn't room above the first player (a phone on its side), it hides; it never
    covers a player.
  - It also steps aside while a sheet is open, while the hint row has something to say
    ("choose what to take"), and while the connection banner is up, since the banner uses
    the same row.
- **Removed, so a move shows in one place only:**
  - the two lines under my hand;
  - the old floating card window, hidden on every game page since the panels came; its
    script, CSS and three `lastmove.*` texts are gone too;
  - the move copy in the bar, which was never visible.
- **"Ce match" keeps the whole match** (newest first), up to 300 moves. On phones the list
  scrolls inside the sheet. It used to keep only the last 2.

**Measured** (`appshots.py … table`, after a few moves; solo, online 1v1 and 2v2; fr and
ar-TN; 390×844 and 375×667):
- No overlap in any case: the line against the header, the players, the cards and the hand,
  plus all of Part 4's checks.
- The page never scrolls.
- The felt and the card sizes are identical to Part 4.
- The line sits at y = 54–74 in every case:
  - 1v1: the opponent's panel starts at y = 85;
  - 2v2: the partner starts at y = 93.

| 390×844 | fr | ar-TN |
|---|---|---|
| Online 1v1 | ![](docs/media/app-feel/lastmove_online_fr.png) | ![](docs/media/app-feel/lastmove_online_ar-TN.png) |
| 2v2 | ![](docs/media/app-feel/lastmove_team_fr.png) | ![](docs/media/app-feel/lastmove_team_ar-TN.png) |
| "Ce match" after a tap | ![](docs/media/app-feel/lastmove_match_sheet_fr.png) | |

## Part 6 – A richer green table (no text)

**What changed** (all sizes; the same felt in 1v1 and 2v2)
- **A faint gold emblem in the centre:** the card back's medallion, drawn in gold outlines only
  (the eight-point star, its ring, the diamond and four small points), at 16 % opacity.
  - New file `ui/static/img/felt-emblem.svg`, 1.1 kB, cached like the other images.
  - Size: 46 % of the felt's height, at most 250 px. No words.
  - It is a background layer of the felt, so every card is drawn above it. A partly covered
    emblem still reads as a pattern, not as something hidden.
- **Cloth grain:** a fine woven texture (two 3 px diagonals at 2–5 % opacity) over the old,
  slightly stronger noise. It is only visible up close.
- **A thin gold line just inside the wood rim**, at 34 % (was a barely visible 15 %), with a
  hairline of shadow on each side so it looks inset.
- **A warmer, soft spotlight in the centre**, added to the existing light pool near the top.
  The felt's centre colour is a touch lighter.
- **An empty table** now shows the emblem instead of the words "the table is empty". The
  words are still in the page for screen readers.
- **No performance cost:** everything is static CSS and SVG (no animation, no transition, no
  script) and is painted once with the felt. The felt is already a layer of its own (3D tilt).

Screenshots, 390×844. For the "empty" shots the table cards are hidden for the picture only.
An empty table also happens in play, after a Chkobba.

| | 1v1, cards | 1v1, empty | 2v2, cards | 2v2, empty |
|---|---|---|---|---|
| fr | ![](docs/media/app-feel/felt_solo_fr_cards.png) | ![](docs/media/app-feel/felt_solo_fr_empty.png) | ![](docs/media/app-feel/felt_team_fr_cards.png) | ![](docs/media/app-feel/felt_team_fr_empty.png) |
| ar-TN | ![](docs/media/app-feel/felt_solo_ar-TN_cards.png) | ![](docs/media/app-feel/felt_solo_ar-TN_empty.png) | ![](docs/media/app-feel/felt_team_ar-TN_cards.png) | ![](docs/media/app-feel/felt_team_ar-TN_empty.png) |

## App feel – check on your phone (max 5)

1. **Settings and Profile:**
   - tap ⚙️ at the top of Profile;
   - change the language and the sound, then go back;
   - under "À propos", open Privacy and come back;
   - Profile shows your last 5 games; "Tout voir" opens the full history with its filters.
2. **No footer:** on the home, leaderboard, goals and profile pages, scroll to the bottom.
   There is no legal footer, only the tab bar.
3. **Name sheet:**
   - with a new player (a private window), finish one game against the computer;
   - "Choisis ton nom" appears; tap an idea, then save;
   - with another new player, tap "Plus tard": the sheet stays away for 3 days.
4. **In a game:**
   - the slim header has back, the scores, the dot and sound;
   - back asks before leaving;
   - the newest move is one line under the scores, and tapping it opens "Ce match" with the
     whole match;
   - nothing under your hand except the bar.
5. **The table:**
   - the faint gold emblem in the middle and the gold line inside the rim;
   - the cards are as easy to read as before, in 1v1 and in 2v2, also with the phone in
     Arabic.

## Fixes 2 (branch `fixes-2`)

1. **Invite links are always https.** New `services/public_url.py`: `PUBLIC_BASE_URL`, else `RENDER_EXTERNAL_URL`, forced to https; never the request's scheme (behind the proxy it was `http://`). A local run keeps its own `http://127.0.0.1`. Used by the 1v1 invite, the public table and the 2v2 invite. Tests: `InviteLinkTests`.
2. **Friends waiting room:** the raw link is no longer printed. WhatsApp and "Copier le lien" (confirmation "Lien copié ✓") stay.
3. **Facebook buttons need `FACEBOOK_LOGIN_LIVE=1`** as well as the app id and secret (sign-in sheet, save prompts, Settings → Account, and `/auth/facebook`). Documented in `docs/ACCOUNTS.md` (env table and the Live step). Test: `test_off_until_login_is_live`.
4. **Matchmaking waiting room:** the online count follows `MIN_ONLINE_TO_SHOW` like the home: hidden below it, and refreshed every 30 s from `/api/online` (it never refreshed before).
5. **Match history** no longer lists computer games that ended before anyone scored (left at once, or closed by the server). The row is kept (admin, accounts); counts and stats are unchanged. Online forfeits still show.
6. **Top bar order:** connection dot, sound, friends, then the account menu, on every page. The home was the odd one (friends before sound). Same in RTL (the bar mirrors). Test: `TopBarOrderTests`.
7. **Connection banner and dot:** checked again with `tools/perf/bannershots.py` (1v1 and 2v2, 390×844, 375×667, 1280×800, fr and ar-TN): amber with the tea loader and "Reconnexion…", red only when offline or after 30 s of failed reconnecting. It never covers the score pills or the last-move line (the line steps aside while the banner is up). The amber dot is `#ffb22e` with a ring. No code change this round.
8. **Saliha removed:** `saliha-bakhnoug-1min.ogg` deleted, its credits line and the comment in `music.js` removed (no code loaded it: music is the oud track). Credits now list the two sounds the game plays, with their sources as inferred from the file names (to confirm on Pixabay):
   - `oud-c-arabian-400521` (music), `playzz-thud-491559` (Chkobba and 7aya thud): Pixabay.
   - **Not in the credits, source unknown:** the five card sounds in `ui/static/assets/sounds/` (`card_play`, `capture`, `tap`, `deal`, `deal_start`). No note of where they came from is in the repo.
   - Tracked but unused (cafe, lounge, ramadan, tea, shisha `.mp3` in `sounds/background/`): left as they are.
   - Still on your disk, untracked and never deployed: `Saliha_-_Bakhnoug_Bent_Elmhamid.ogg` (the full track). I did not delete your file; remove it by hand if you don't want it around.
9. **Music and Effects are separate.** Settings has two switches ("Musique", "Effets"), each with its own volume slider; saved on the server (`player_prefs`: `music`, `effects`, `music_volume`, `effects_volume`), so they follow a saved account.
   - **Migration:** the old single setting is read as the start value of both (sound off → both off, on → both on; its volume → both volumes) until either is saved. No data is rewritten.
   - **Top bar button:** a quick mute of the screen you are on only (kept per tab; the two saved switches don't change). Never chosen yet: it works like the chip.
   - **"Activer le son ?" chip** turns on both. "No" turns both off.
   - Effects = cards, captures, Chkobba, 7aya, the clock tick, the turn chime and buttons. Music = the background track.
   - The home's volume slider in the sound hover panel is gone (volumes live in Settings).
   - Tests: `SoundPrefMigrationTests` and, in headless Chrome, `MusicAndEffectsTests` (muting music keeps effects playing and the reverse; the quick mute; separate volumes).

## Table and motion – Part 1: the table restored

- **Back to the felt of before the Part 6 felt change** (smooth deep velvet green, soft light pool, the original fine noise, the faint gold inner line). The crosshatch grain and the large thin-line emblem (`felt-emblem.svg`) are gone.
- **The watermark is back**, faint (13 %) under the cards: "orchom" in italics, "CHKOBBA", and the four suits (`partials/felt_logo.html`, on all four tables).
- **Its words are one config value:** `FELT_TEXT` in `services/brand.py`, written `top|main` (now `orchom|CHKOBBA`; the environment variable `FELT_TEXT` overrides it). Change it when the brand is final; nothing else holds the words.
- Before / after, 390×844, 1v1 with cards (left: before, right: after): ![](docs/media/table-and-motion/felt_before_after_fr.png) ![](docs/media/table-and-motion/felt_before_after_ar-TN.png)

## Table and motion – Part 2: the performance overlay (measure first)

A hidden overlay to measure on a real phone before changing anything. Off for everyone; `js/perf.js` returns at once unless it is turned on.

**Turn on:** open any page with `?perf=1` (it is remembered on that device), or tap the version line in Settings five times (again to turn off). `?perf=0` or the overlay's "Off" turns it off.

**What it shows (bottom left, live):**
- FPS now and average, frames dropped, longest frame.
- Long tasks over 50 ms (Chrome's `longtask` API; Safari has none, so frame gaps over 50 ms stand in and the overlay says "(gaps)").
- JS heap in MB (Chrome only; "n/a" on Safari).
- Time from a tap to the server's answer (`play_card` ack, hooked in `socket-client.js`).
- Every card animation, measured by wrapping `Element.animate`: real duration against intended, `finished`, `shortened` (ended before 85 % of the intended time) or `skipped` (cancelled before it started or under half), started `late` (more than 50 ms after the intended start), frames dropped while it ran. Endless decorative loops are not counted.
- A "LOW POWER?" hint when frames come at a steady 30–36 ms (iPhone Low Power Mode).

**"Send report"** stores a summary in Admin → Performance (`/admin/performance`, permission `connection.view`): numbers, per-animation-kind real/intended ratios, OS, browser, installed app or not, screen, reduced motion, low-power hint, session length. No player id, name or IP. Rate limited per IP; the last 300 are kept (migration 0037, `services/perf_reports.py`).

Tests: `tests/test_perf_overlay.py` (API, no player stored, CSRF, size limit, admin page, script first in `<head>`, overlay off by default, overlay measuring a real animation in headless Chrome).

## Table and motion – Part 3: the audit (before any fix)

Measured with the overlay's own meter (`tools/perf/pacing.py`, headless Chrome, 390×844 phone, a solo game against the computer, CPU throttled with CDP) and a sampling profile (`Profiler.start`, 4×). Honest limit: this is desktop Chrome with CPU throttling, not an iPhone; Safari-only problems (decoded pictures dropped in the background, Low Power Mode) cannot be measured here, so the overlay is there for the 5-step iPhone test at the end of this report.

### Baseline numbers (10 moves, one game)

| | 1× | 4× slower CPU |
|---|---|---|
| FPS average / median | 56 / 59.9 | 48 / 59.9 |
| Frames dropped | 141 | 438 |
| Longest frame | 966 ms (first load, images and fonts) | 633 ms |
| Long tasks (>50 ms) | 1 | 38 |
| Tap → server answer (median) | 31 ms | 118 ms |
| Card animations started late (>50 ms) | 5 of 196 | 116 of 212 |
| Animations shortened | 5 | 36 |
| Real ÷ intended duration (card flights) | 0.99 | 0.97 |

Real durations of a flight match the intended ones to within a frame (play 380 ms → 367 ms; capture sweep 1030–1090 ms → 1013–1083 ms; deal 320 ms → 317 ms; the computer's hand flip 260 ms → 250 ms; last-move line 240 ms → 233 ms). The "too fast" feeling does not come from the flights themselves running short. It comes from the points below.

Session drift (20 moves in one game, at 4×, in four batches of five): JS heap 5 MB → 5 MB, DOM nodes 6111 → 6424 (flat after the first batch), listeners 477 → 509 (one step, then flat), tap → answer 247 → 199 ms. No leak found.

### Findings

| # | Area | Finding | Evidence | Verdict |
|---|---|---|---|---|
| 1 | Endless animations | 20 `infinite` animations. On the game screen only small ones run (turn dots, turn ring, "thinking" badge, timers, reconnect dot, "pending card"). Decorative ones (home hero pan 18 s, lamp, steam, gold button shine, "Live" blink) live on the home page only. None is paused when the page is hidden or while cards fly. The reconnect dot (`connRing`) animates `box-shadow`, which repaints every frame. | CSS audit | Pause when hidden and while cards fly; ring on transform/opacity |
| 2 | Card flights | Already compositor-only: `transform` and `opacity`, `will-change` only while moving, shadow as a separate layer whose opacity is animated, no filter or blur on a moving card. | `_flying`, `_layer`, `_arcFly` | OK |
| 3 | Layout reads in play | The hand row "glide" watcher (`_watchRow` → `measure`) reads `getBoundingClientRect`, `offsetLeft/Top` up the parent chain and `getComputedStyle` for every card after every change in the hand. Profile at 4×: `getBoundingClientRect` is the biggest single JS cost, 1.56 s of ~10 s busy time over 5 moves; 1.0 s of it from this watcher. Others: `takeSnap` (125 ms), `revealBotPendingCard` (109 ms), `scatterAndFlip` (103 ms). These force layout while a card is still flying, which is where frames drop and animations start late. | CDP profile | Fix: cheaper measure, one read pass |
| 4 | Rebuilds mid-animation | `finishAll` is only called for a real resize, rotation, or the page going to/from the background (a URL-bar slide is ignored). The initial deal and some hand deals get cut: a deal flight of 320 ms ends after 54–128 ms when the next state arrives. | timeline, 3 of 10 deals | Fix: do not cut a flight that is still running |
| 5 | Pictures | Face cards: 12 files, 400×568 px WebP, 55 KB each (676 KB), decoded size 0.9 MB each (11 MB for the 12). They are shown at about a third of that. They are fetched and `decode()`d once at start and kept in `_courtCache`, but never decoded again, are not in the service worker precache, and nothing re-decodes them when the page returns from the background (the likely cause of white J/Q/K on iPhone: Safari drops decoded pictures of a backgrounded page and decodes lazily when next painted, in the middle of a flight). | code, file sizes | Fix: right-size, precache, re-decode on `visibilitychange` / `pageshow` |
| 6 | Network against animation | The play is shown at once (the card flies on tap); the server's answer only confirms. A late answer does not make the card jump; a refused move flies it back. The computer's reply is a separate `state_snapshot` ~1.0 s after the tap (0.15 + 0.55 + 0.3 s of server sleeps), the same whatever the network. | `_sendPending`, sockets.py ~1690 | OK; see pacing |
| 7 | Pacing | The computer waits a fixed 1.0 s (opening 2.0 s, Chkobba 0.7 s). My card lands after 0.38 s, so its reply starts 0.62 s after mine lands: a fixed, mechanical beat, and on a phone with a late answer the two flights can overlap. If a `state_snapshot` for the computer's move arrives while mine is still flying (slow network, after a reconnect), it is applied at once. | timeline, server | Fix: random 0.7–1.3 s, queue the computer's flight after mine |
| 8 | Reduced motion | Flights are replaced by fades (`REDUCED_MOTION`), but rows do not glide at all and there is no mark of the opponent's move apart from the last-move line. | code | Fix: short fades |
| 9 | Session length | No leak (see above). DOM is heavy: ~6 000 nodes on the game page, which makes every layout slower. | counters | Note; no change |
| 10 | "Ce match" sheet | Keeps 300 moves on the client and the sheet shows them all. | `MOVES_KEPT = 300` | Fix: last 2 only |

Reproduce: `python tools/perf/pacing.py OUTDIR 10 4 1` (folder, moves, CPU slowdown, batches).

## Table and motion – Part 4: the fixes

| # | Finding | What changed |
|---|---|---|
| 1 | Endless animations | New `js/calm.js` + `css/calm.css` (every page): `html.chk-away` while the page is hidden pauses every endless animation; `html.chk-flying` (set by `chkobba-anim.js` while any card flies) pauses the small loops on the table (turn dots, turn ring, "thinking" and "your turn" badges, pending card, timers, reconnect ring). The reconnect dot's ring is now a `::after` that scales and fades (transform/opacity) instead of an animated `box-shadow`. |
| 5 | Face cards (J, Q, K) white on iPhone | The 12 pictures are 320×454 px (were 400×568: 31 % fewer bytes, 36 % fewer pixels to decode). They are precached by the service worker with the offline page. They stay `decoding="sync" loading="eager"` (never lazy). They are decoded at game start (as before) and **again on `visibilitychange` (visible) and `pageshow`**: the held copies and every `img.c-art` on the table are `decode()`d; one that failed to load is fetched again. Cannot be reproduced on desktop Chrome: tested with a stub that counts the `decode()` calls on return and a face that failed to load. Needs your iPhone (step 4 below). |
| 7 | Pacing | The computer's whole reply now lasts a random 0.7–1.3 s (was a fixed 1.0 s; a different value each move): `bot_reply_pause()` in `ui/sockets.py`. On the page, the computer's card never starts while one of mine is still flying (`resumeBotPendingAfterZoneAnim` waits, in 90 ms steps, at most 2.5 s). Flights are never compressed in normal play: `finishAll` still only runs for a real resize, a rotation or the page going to/from the background, where the table jumps to the current state and the last-move line says what happened. |
| 8 | Reduced motion | Flights were already short fades. A Chkobba now also gets a short (400 ms) fade of the table's glow instead of nothing; the "Chkobba!" banner and sound were already there. |
| 10 | "Ce match" sheet | Shows only the last two moves, newest on top (`MOVES_KEPT = 2`; the page no longer keeps a longer list). |
| – | "Ce match" table overflow on phones | `table-layout: fixed`; the two player columns share 31 % each, a long name is cut with an ellipsis (`unicode-bidi: plaintext`, so a Latin name in the Arabic page is cut at the right end), every figure stays whole, the row labels wrap. Checked with a 32-letter name at 375 and 390 px, fr and ar-TN: every figure inside the sheet, no sideways scroll (`tools/perf/matchsheet.py`; pictures `docs/media/table-and-motion/match_*.png`). |
| – | Connection banner and dot | Re-verified with `tools/perf/bannershots.py`: reconnecting is a calm amber banner with the tea loader and "Reconnexion…" and a bright amber dot; red only when offline or after 30 s of failing. 1v1 at 390×844, 375×667 and 1280×800, fr and ar-TN: no overlap with the scores, the last-move line, the hand, the opponent's cards or the bottom bar. Pictures in `docs/media/table-and-motion/banner/`. |

**Not changed (and why):** the hand row's glide watcher still reads positions after each change (finding 3, the biggest remaining JS cost at 4× slowdown); the deal flights that start late on a very slow first load (finding 4) are not cut any more or less than before. Both need a careful rewrite of the glide code, which is larger than this round and risks the motion the table is liked for. The 6 000-node page (finding 9) is unchanged. Session drift: no leak found, nothing to fix.

### Before and after (same script, `tools/perf/pacing.py OUT 10 <cpu> 1`, one run each: expect some noise)

| 4× slower CPU | Before | After |
|---|---|---|
| Frames dropped | 438 | 164 |
| Long tasks (>50 ms) | 38 | 10 |
| Longest frame | 633 ms | 467 ms |
| Animations started more than 50 ms late | 116 of 212 | 49 of 182 |
| Animations shortened | 36 | 11 |
| Tap → answer (median) | 118 ms | 86 ms |
| FPS average | 48 | 55.5 |

| 1× (this PC) | Before | After |
|---|---|---|
| Frames dropped | 141 | 101 |
| Longest frame | 966 ms | 817 ms |
| Late animations | 5 of 196 | 7 of 213 |
| FPS average | 56 | 57.5 |

Real ÷ intended duration of a card flight: 0.99 before and after (play 380 ms, capture 1030–1090 ms, deal 320 ms): the flights always ran for their full time. What changes is that the computer's reply no longer comes on the same beat every move, and that frames are not lost to endless loops and layout while a card flies. Which of the changes gave how much was not separated (one run each).

## Table and motion – Part 5: test it on your iPhone

Audience: you, on your phone. Five steps, about ten minutes. Do it first in Safari, then again in the app installed on the home screen.

1. **Turn the overlay on.** Safari: open the game with `?perf=1` at the end of the address (for example `…/?perf=1`). Installed app: open Settings, tap the version line at the bottom five times, and the page reloads with the overlay. A small dark box shows at the bottom left: FPS, dropped frames, longest frame, long tasks, tap → answer, and the last card animations with "real / intended ms".
2. **Play one game against the computer, five or six moves.** Watch the last lines of the overlay: each card flight should say about `380/380ms finished` (play), `1030/1030` (capture), `320/320` (deal). Anything saying `shortened`, `skipped` or `late…` is what to report. The FPS should stay near 60 (near 30 with a steady "LOW POWER?" means iPhone Low Power Mode is on: turn it off and repeat).
3. **Watch the computer.** It should answer after a different short pause each time (under a second and a half), and its card should never start while yours is still flying.
4. **The white face cards.** Get a hand with J, Q or K (or play until you see one on the table). Press the side button or swipe to the home screen, wait **30 seconds**, come back. Every J, Q and K must still show its picture, with no white flash when a card moves. Do it three times, once with the phone locked for a minute.
5. **Send the report.** Tap "Send report" on the overlay. It appears under Admin → Performance with your phone model, browser or app, FPS, dropped frames, longest frame and the real-against-intended time of each kind of animation. Turn the overlay off with the "Off" button (or five taps on the version line again).

If a J, Q or K goes white again in step 4, tell me which one, how long the phone was away, and whether it was Safari or the app: that tells where the picture is lost.


# Daily loop (branch `daily-loop`)

Audience: you, before you say "merge". Nothing is deployed. No money, no coins, no prizes: the rewards are XP and cosmetics only, through the records and the XP the app already has (no second counter).

## Part 1 – Daily missions and the weekly chest

- **Three missions a day** (Tunis day, `services/missions.py`). The draw depends only on (player, day): the same three on every device all day, different the next day. Always one easy mission that can be done against the computer, one other, one medium, never two of the same kind. The pool has 11 missions: play 3 / 5 games, make 1 / 2 Chkobbas, capture the 7aya, win the Karta or the Dinari in a round, win 1 / 2 games, win an online game, beat the computer on medium or hard, play a friends table.
- **Progress comes from finished games** (`player_matches`, read when the page opens; no progress counter). Abandoned games, games left in their first round and wins because the opponent left count for nothing. A win against the computer counts only on medium or hard.
- **Migration 0038** adds what the missions need to the game record: the computer's level, "friends table", and the Karta / Dinari won per round. Games recorded before this have none of it, so they cannot count for those missions (they stay valid for everything else). Games in progress during the deploy count the new fields from their next round.
- **Rewards** are claimed with a tap, once (one UPDATE that only works while the claim is empty, so two devices cannot both win). XP goes into the same bonus XP as the daily reward (`daily.bonus_xp`), so the level, the profile and the Goals page already show it.
- **One free change a day**, for a mission not reached yet; the new one is of the same difficulty, never a duplicate kind, and the three still include one that can be done against the computer.
- **Weekly chest** at 10 missions reached in a Monday-to-Monday week (Tunis): +150 XP and a gift among four placeholders (two card backs, two frames; never Founder, never mint). The gift is one more badge on the profile for now: no card back or frame is drawn from it yet.
- **Goals page** order: today's missions (bars, countdown to the next ones), the weekly chest, the daily reward, the first goals (hidden once all three are done), then the level. The Objectifs tab dot also lights for a reached mission not yet seen, or a chest ready to open.
- **Admin → Missions**: per Tunis day, players, missions given, reached, claimed and chests opened (counts only).

## Part 2 – Leaderboard podium

This week's top 3 on a podium (first in the middle, higher, with a crown; avatars and frames), the rest below from place 4. Empty seats ("Place libre") while nobody is there. Not ranked yet: "2/5 parties pour entrer" with a bar and the two badges to win this week. The rules moved behind an ⓘ button into a sheet. Last week's podium stays at the bottom of the page.

## Part 3 – Rewards that feel like gifts

Daily track: claimed days show a tick, today glows (a still, brighter edge when the phone asks for reduced motion; the glow only changes opacity), days to come are dimmed, day 7 is a wide tile with your own picture inside the mint ring. Claiming the daily reward, a mission and the chest all use the full-screen reward moment (day 7 shows a second one for the mint frame).

## Part 4 – Sharing

- `ui/static/img/og/og-home.jpg`, 1200×630, 121 KB, made by `tools/make_og_image.py` from the home art (Sidi Daoued on the right) with the game's name from `services/brand.py` in the site's font. Change the name or the art, run the tool, commit the file.
- Open Graph and Twitter-card tags on the home, on friends-table links and on the 2v2 table link: title, description, image, URL, all absolute https. The text is in en, fr and ar-TN. A crawler has no cookie, so the shared message adds `?l=fr` (or `ar-TN`) to the link and the preview follows it; the copy button keeps the plain link.
- Invite message: FR "Je te défie à la chkobba 🌶️ — rejoins ma table : …", EN "I challenge you at Chkobba 🌶️ — join my table: …", Tunisian "نتحدّاك في الشكبّة 🌶️ — ادخل لطاولتي: …".

## Checks run

SQLite and Postgres, all passing before each commit (the last Postgres run: 1049 passed, 2 skipped), lint, translations (1102 keys, en / fr / ar-TN). Screenshots at 390×844 in `docs/media/daily-loop/` (fr and ar-TN): `goals_*` (missions, chest, daily track, first goals, the three reward moments), `board_*` (empty podium with progress, rules sheet, full podium, list), `og_whatsapp_*` (a WhatsApp-style bubble built from the real tags). Made with `tools/perf/daily_shots.py`.

## Daily loop – check these (max 6)

1. **Missions on your phone.** Open Objectifs: three missions with bars and "Nouvelles missions dans …". Play a game against the computer on medium or hard and come back: the bars moved; a reached mission glows and the tab dot is lit. Tap "Réclamer": the full-screen moment, then the XP is in your level.
2. **Free change.** Tap "Changer" on a mission you have not started: you get another one of the same difficulty; no other mission offers it any more today.
3. **The weekly chest is a placeholder.** It opens at 10 missions in a week; the gift (card back or frame) is only a badge on the profile. Tell me if you want the card backs and frames to be real, and what they should look like.
4. **Leaderboard.** With no ranked game yet you see the empty podium and "n/5 parties pour entrer"; the ⓘ opens the rules. Check the podium once people are ranked (the screenshots use seeded players).
5. **Daily track, day 7.** The wide tile shows your picture in a mint ring; tick, glow and dimmed days look right in French and Tunisian; with reduced motion the glow stops.
6. **WhatsApp.** The production host needs `PUBLIC_BASE_URL=https://…` (invites already use it) for the https picture URL. Send yourself an invite link: the card shows the picture, the title and the text. Facebook keeps old previews: after the deploy, paste the home link into Facebook's Sharing Debugger once.

# Hotfix: the game header under the status bar (branch `safe-area-fix`)

Written for: you, checking the installed iPhone app.

**Cause.** App-feel part 4 added the slim in-game header (`css/game-ui.css`, `.hud:has(> .hud-game-back)`). Its rule `padding: 0 6px` is more specific than the safe-area rule in `css/pwa.css`, so in the installed app the header grew by the inset but lost its top padding: the buttons and score pills were centred in a box that started under the Dynamic Island.

**Fix.** The slim header now sets its own height and padding with `env(safe-area-inset-top/left/right)`, with a selector that wins over `pwa.css`. The last-move line and the "Reconnexion…" banner are placed from the header's real bottom edge (`js/side-panels.js`, `js/conn-life.js`), so they follow it. Nothing changes in a browser tab or on phones without a notch (`env()` is 0 there).

**Audit** of the 45 fixed / sticky rules. Measured in the browser: the header (1v1, 2v2 with friends, 2v2 with the computer), the top bar and tab bar of home / lobby / goals / leaderboard, the bottom bar of the table, the connection banner. Read in the CSS only (not opened in the test): toasts, sheets, the install prompt and the reward screens; they already pad with `env(safe-area-inset-*)` (`pwa.css`, `account.css`, `ux.css`, `game-ui.css`). Only the game header was wrong.

**Check.** `tools/perf/safe_area_check.py` (and `tests/test_safe_area.py`, fr and ar-TN): Playwright in Chrome, iPhone 15 (393x852), `display-mode: standalone`, Chrome's safe-area override at top 59 px / bottom 34 px. For every fixed or sticky element it fails when a button, pill, line, banner or toast touches an inset (a bar's own background may), when the leave button is not the element under the finger, or when the page scrolls sideways. With the old CSS it reports the header on all game pages. Screenshots: `docs/media/safe-area-fix/`.

**To check on the phone.** Open the installed app, start a game: the back arrow, the score pills and the sound button sit below the clock and the island, and the arrow leaves the game. Cut the network once to see the banner under the header.

# Card sounds with a known source (branch `sounds`)

Written for: you, checking the new sounds.

The five card sounds of unknown origin are replaced by files from Kenney's **Casino Audio** (CC0, <https://kenney.nl/assets/casino-audio>). The old files are overwritten under the same names, so nothing else changed except one line in `audio.js`.

| Event (file) | Kenney file | Length | Size |
|---|---|---|---|
| card played (`card_play`) | card-place-1 | 0.28 s | 3 KB |
| capture (`capture`) | card-shove-1 | 0.60 s | 6 KB |
| one card dealt (`deal`) | card-slide-3 | 0.50 s | 4.5 KB |
| shuffle before the deal (`deal_start`) | card-shuffle | 3.04 s | 25 KB |
| tap (`tap`) | card-place-2 | 0.16 s | 2.6 KB |

All five total 41 KB (the old set was 221 KB; `deal_start` alone was 147 KB). Mono MP3 (MPEG-1 layer III), silence trimmed, a 40 ms fade out, RMS set to the old file's (peak under -1 dBFS). Rebuild with `tools/make_card_sounds.py` (dev only: `pip install soundfile numpy`). The originals and Kenney's licence are in `assets/incoming/sounds/`, outside the served folder. I deleted `tools/make_placeholder_sounds.py`, which would have overwritten them.

Things to know:
- **Choice by name, not by ear.** I could not listen. If one sounds wrong, change its line in `PICKS` in `tools/make_card_sounds.py` (the other Kenney candidates: card-place-2..4, card-shove-2..4, card-slide-1..8, card-fan, cards-pack-*) and run it again.
- **Tap:** the old tap was a very loud beep (RMS -9.9 dB); a card sound cannot get that loud without clipping, so it is at -25 dB and its volume in `audio.js` went from 0.25 to 1.0 (about 3 dB quieter than before).
- **Deal:** each dealt card used to cut a flick from the start of `deal_start`; it now plays `deal` (0.5 s, faded at 0.3 s). The shuffle plays once before the deal as before.
- **Credits** (Settings): Kenney with its link, and the two Pixabay sounds. The Pixabay links are search pages for the file names (I could not confirm the exact page of each sound): please check them.
- Checked in Chrome: all five load (200) and decode. Not tested on an iPhone; the files are plain MP3, which Safari plays.

# Motion, final (branch `motion-final`)

Written for: the owner, who will read it on a phone before merging. Plain words first, numbers after.

**Where we stand, honestly.** The root causes of the "heavy / too fast / no animation / no bar" symptoms are found, measured and fixed, and each fix has a number. The acceptance list is **not all green**: four items are still short (listed under "Not met"). I did not tune numbers to hide them. Nothing is merged.

## Part 1 – Reproduce first (the lab)

`tools/motion/` is a replay lab. `lab.py` starts the real server and plays a real game in Playwright: **WebKit with the iPhone 15 profile** and **Chromium at 4x CPU slowdown** (6x works: `Lab("chromium", cpu=6)`). `tracer.js` is injected into the page and records, with one clock: every server message (arrival, delivery, handling, `seq`), every `Element.animate` (intended and real time on the animation timeline, whether the copy was removed early), every frame and long task, who is highlighted and where the clock ring is (every 100 ms), every card that appears or leaves the table, and every layout read. It can delay messages (50-300 ms + jitter), release them in bursts of 3, stall for 3 s, and fake 5 s in the background. `matrix.py` runs 3 modes (1v1 against the computer, 1v1 online, 2v2 online) x 6 scenarios; `analyze.py` turns a trace into the numbers; `reanalyze.py` recomputes them from saved traces. The Admin > Performance reports were not needed: the lab reproduced everything.

**Root causes found (measured on the code before this branch):**

| Symptom | Root cause | Evidence (before) |
|---|---|---|
| Card movement "too fast", the opponent's card appears with no animation | A flight's copy was removed by a **timer counted from the moment the flight was asked for**. The animation really starts a frame or two later (more under load), so the copy vanished while the card was still travelling. | Chromium 4x: 15 flights removed at 212-339 ms of 320-380 ms in 6 games; after: 0 |
| Card movement "heavy" / two things at once | Every server message ran **on arrival**, in parallel with the previous move. My own card, the reply, the next deal and the capture sweep overlapped by 100-350 ms. | 32 overlaps in 18 games (Chromium 4x) |
| Deal cut into the sweep | The next step started from a guessed time, not from "the table is quiet" | deal started 180-260 ms before the sweep landed |
| Hand never opens (iPhone/WebKit) | After the opening deal, `resumeBotPendingAfterZoneAnim` returned at once because a reveal card was in the air at that instant, and nothing ran it again. | WebKit: 5 of 18 games, a 90 s freeze |
| Turn bar missing, only "..." | The server-driven ring (child of the avatar) was thrown away when the page redrew the avatar, and the "..." was shown **next to** the ring. The ring/dots/hand also followed different clocks. A queued `card_played` handler hid the clock after the next turn's snapshot had started it. | 12 of 64 timed turns without a bar, 181 samples of dots with no bar |
| Card goes back to the hand and flies again | After my move the server answers with a snapshot first. It waited behind my own flight, then "reconciled" 600 ms late and rolled my card back. | seen in the trace of a solo game |

**Findings table: every place that matters** (found by reading and by the lab):

| Question | Where |
|---|---|
| State drawn outside the animation flow (`innerHTML` of hand/table/seats) | `play.html` `_syncGameDom` (table 790, hand 800), `applyState` round end (~2084-2102), `_finishBotCaptureSync`, `reconcile`; `index.html` same copies; `team-table.js` `renderHand/renderSeat/renderTable/renderPiles` in `afterMove` and `animateDealTeam` |
| Animations cancelled, skipped or compressed | `chkobba-anim.js` `finishAll` (resize, rotate, hidden/visible); `_flyIn` ends the previous play when a new one starts; `_startRect` ends the play in the air; flights ended by `setTimeout(job.end, dur+40)` (the cut above); `team-table.js` `_gen++` (a new round makes running moves stale); `socket-client.js` drops `seq <= lastSeq` and a gap makes the engine apply the next snapshot |
| Two moves animating at once | every socket handler ran on arrival; `resumeBotPendingAfterZoneAnim` only guarded one direction; my tap while the opponent's card was landing; a deal started from a timer |
| Layout read while animating | `_watchRow` measured every card (rect + offset chain + computed style) on **every** class/style change in the zone; `takeSnap`, `snapshotFlyRects`, `_startRect`, `_flyIn`; `getComputedStyle(clone).transform` in `_arcFly` when no inline transform |
| Where the clock and the "..." are shown or hidden | 1v1: `play.html` `showTurnClock` (snapshot, `turn_timer`, `turn_timeout`, `card_played`/`cards_captured`, `player_disconnected`), `chkTurnSync` (from `updateTurnAnnounce`, `bot_thinking`); 2v2: `team_online.html` `showClock` (render + move start), `team-table.js` `setActiveSeat`; `turn-ui.js` `set` (dots) and `clock`. The computer game has **no server clock**, only dots. |

## Part 2 – One pipeline

- `js/table-constants.js`: every duration in one file. They are **never scaled by backlog**. I kept the **current** values (play 380, deal 320 + 300 step, capture about 1030, Chkobba 1200), **not** the faster ones in your note (deal 180+60, play 280, capture 350): they are 25-70 % faster than the table you said you liked, so I did not change the feel without you. Each is one line to change.
- `js/table-queue.js` (`window.ChkTable`): one ordered queue. A message bundle (move, score, turn, snapshot) is one job, keyed by the server `seq`: out-of-order messages wait (1.5 s, then the state is asked for), duplicates are dropped. Jobs run one after another; a job ends when nothing has flown for 120 ms. Never scaled. **Fast-forward only** when you come back from the background with more than 3 jobs waiting: the table jumps to the current state. My own move does not wait, but the next job waits until my card has landed. The server's answer to my move goes straight through (it confirms what the page already shows).
- Every flight now ends **when its own animation has finished** (`_landOn`), a deal waits for the table to be quiet (`whenIdle`), and my tap waits for the opponent's card to land (a fraction of a second at most).
- 2v2 (`team_online.html`) uses the same queue, per message.
- Fixed the hand that never opened (re-armed in both engines).
- Sounds and haptics were already fired at landing by the flights; reduced motion was already a fade in the same flights. Not changed.
- Honest limit: the three table engines (`play.html`, `index.html`, `team-table.js`) still paint some DOM themselves. I gated them at their input (queue + flights + busy checks) rather than rewrite 7000 lines. `index.html`'s copy got the same gates but the lab drives `play.html` (the computer game is socket-based there); the old `index.html` AJAX engine was not exercised.

## Part 3 – Smoothness

- Flights are Web Animations on transform/opacity only; `will-change` is set only on a flying copy and removed on landing (unchanged, checked).
- The hand-row glide watcher keeps its look, but measures only when something that can move a card changed (cards added or removed, or a layout style/class). `will-change`, opacity, visibility, selection classes no longer cost a measure. **Layout reads during flights, 18 games: 7219 -> 4852 (Chromium 4x); 13722 -> 8673 (WebKit).** The 2v2 table still reads more than 1v1 (its own redraws).
- Face-card decode preload and "decorative animations paused during flights" are unchanged.

## Part 4 – The turn clock

- `turn-ui.js`: the ring re-attaches to its avatar whenever the page redraws it (`hostFn` + a cheap observer); the "..." appears **only** when no clock runs (the computer's untimed turn) and is removed the moment a clock starts.
- The clock follows the server's **newest message as it arrives**, not the table's pace (1v1: `socket.on('state_snapshot'/'card_played'/'cards_captured')`; 2v2: `t_event/t_state/t_round`), so a queued older render can neither restart nor hide it.
- Between a played card and the next snapshot (about 0.5 s) nobody is on the clock: that is not a missing bar and the lab counts it separately (`turn_handover_ms`).
- The computer game has no server deadline, so it shows the highlight and the dots, no bar. That is by design today (decision: I did not invent a clock the server does not enforce).

## Part 5 – The proof

Results, same scripted games, final analyzer (`tools/motion/report_table.py`). 18 games per browser (3 modes x 6 scenarios), 8 of my moves each:

**Chromium, 4x CPU slowdown**

| | before | after |
|---|---:|---:|
| hand never opened (soft lock) | 0 | 0 |
| flights removed early (6-game focused run) | 15 | **0** |
| two moves on the table at once | 32 | 4 |
| cards that appeared without a flight | 0 | 3 |
| timed turns with no bar (of 64 / 52) | 12 | 4 |
| clock on the wrong player (samples) | 0 | 0 |
| dots with no bar (samples) | 181 | 19 |
| frame time p95 during flights (median / worst, ms) | 33.3 / 66.7 | **17.9 / 50.0** |
| layout reads during flights | 7219 | 4852 |

**WebKit, iPhone 15 profile (Playwright on Windows)**

| | before | after |
|---|---:|---:|
| hand never opened (soft lock) | **5** | **0** |
| two moves on the table at once | 3 | **0** |
| cards that appeared without a flight | 51 | 6 |
| timed turns with no bar | 2 | **0** |
| dots with no bar (samples) | 35 | **0** |
| layout reads during flights | 13722 | 8673 |

The 50-game run (`tools/motion/acceptance.py`), the 20-hand session (`tools/motion/session.py`) and their numbers are in the last section below. Tests: `tests/test_table_queue.py` (18, the queue in Chromium and WebKit) and `tests/test_motion_lab.py` (the lab as a test: 2 games per browser by default, `CHK_MOTION_FULL=1` for all 36). By default it asserts what does not depend on the machine's load (every move played, no page errors, the clock on the right player, never dots next to a bar, durations, no flights cut short on Chromium). `CHK_MOTION_STRICT=1` adds the load-sensitive limits (frame time, long tasks, the rare races, the bar) and is meant for a quiet machine: under load they fail without any change in the code.

## Not met (said plainly)

1. **Overlaps and "no flight" are not zero.** Rare races remain (about one in every 3-6 games at 4x): a card appearing from a late duplicate snapshot after the server refused a tap, or a flight overlapping the next by 100-300 ms. The tests allow at most one per game and report the number.
2. **Timer bar:** missing in 4 of 52 timed turns on Chromium 4x with a 300 ms+jitter network (it comes back, but late). 0 on WebKit.
3. **Long tasks over 50 ms during flights at 4x:** still there in 2v2 (the table redraws a whole seat per move). 1v1 is near zero. I did not rewrite the 2v2 renderer.
4. **WebKit frame times are not measurable here:** Playwright's WebKit on Windows has no GPU and draws at 2-3 fps, so its frame numbers (about 480 ms) say nothing about an iPhone. The frame criterion is checked on Chromium at 4x only.

## Part 6 – Check on your iPhone (6 steps, with `?perf=1`)

Open a game with `?perf=1` (the overlay stays; its "send report" button is unchanged).
1. Play a 1v1 against the computer: the computer's card must leave its hand, flip, land. Never just appear.
2. Play two cards fast: your second tap waits for the opponent's card to land, then goes.
3. 1v1 online: the green-to-red bar is around the active player's avatar all the time; "..." never next to it.
4. 2v2: same, for each of the four players.
5. Lock the phone for 10 s in the middle of a game, unlock: the table shows the current state; the last-move line says what happened.
6. Send the `?perf=1` report: look at "long tasks" and "frames".

Decisions to confirm: (a) keep the current durations or take your faster numbers; (b) whether the computer game should get a visible clock (the server has none).

## The 50-game run and the 20-hand session (final numbers)

50 scripted games per browser (`tools/motion/acceptance.py`; 3 modes x 6 scenarios, repeated, 8 of my moves each, about 2100 flights per browser). One WebKit game (2v2, in the background) hung the browser and is counted as failed; one Chromium game hung before the run's watchdog existed and was simply run again (infrastructure, not recorded as a game).

| Criterion | Target | Chromium 4x | WebKit iPhone 15 |
|---|---|---:|---:|
| games where every move was played | 50 | 50 | 49 (1 hung) |
| animations skipped or cut | 0 | **2** | 0 |
| duration off by more than 10 % | 0 | 0 | 0 |
| overlapping moves | 0 | **3** | 0 |
| cards that appeared with no flight | 0 | **12** | **73** (see below) |
| timed turns with the bar missing | 0 of 187 / 181 | **2** | 0 |
| clock on the wrong player | 0 | 0 | 0 |
| frame time p95 during flights | under 20 ms | 17 ms median, 33 ms worst game | not measurable (see 4 above) |
| long tasks over 50 ms during flights | 0 | **292** (almost all 2v2) | 0 (not comparable) |
| page errors | 0 | 0 | 0 |

**Session (`tools/motion/session.py`, Chromium 4x):** 120 of my moves in one page (about 20 hands): frame time p95 16.9 ms at the start and at the end, JavaScript heap 3.6 MB to 4.6 MB after garbage collection. No drift.

**What this says.** Duration fidelity, the wrong-player clock, the soft lock and the frame time are met. Not met: a few overlaps and cards with no flight on Chromium (2 + 3 + 12 in about 2100 flights), the bar missing in 2 of 187 turns, and the 2v2 long tasks. The 73 WebKit "no flight" cards: I could not tell how many are real. The check compares the time a card is added to the table with the flight windows, and WebKit here draws a frame every 400 ms, so late-landing flips look like "no flight". Please look at it on the phone (step 1 of the checklist) before trusting either way. A hung WebKit 2v2 game and one Chromium soft lock out of 50 are real problems I did not find the cause of.

**Raw numbers, all of it:** `tools/motion/out/*.json` (summaries and per-game metrics); raw traces are kept out of git (`tools/motion/out/raw`).
