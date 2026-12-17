# Legal facts: what the code really does

The source for the privacy policy, terms and impressum
(`ui/templates/legal/`). Every line comes from the code (file references),
or is marked **[VERIFY]** when the code can't prove it (settings at Render,
Neon, Sentry, Google, Meta). Update this file first when the code changes.

There is no `docs/COOKIES.md`: cookies and browser storage are listed here
(section 3).

## 1. Personal data stored

"Kept" means no code deletes it: it stays until the account is deleted or
someone removes it by hand.

| Data | Where (table / file) | Purpose | How long |
|---|---|---|---|
| Random player id (`guest_id`, a UUID; other players can see it) | `guests` (`models/guests.py`) | identify the player's records | **kept**. Never deleted, not even when inactive. On account deletion the row stays, emptied, as "Deleted player" |
| Sign-in token: only its SHA-256 hash, the times created / renewed / expires | `guest_tokens` (`models/identity.py`) | recognise the browser (`chk_id` cookie) | 365 days after the last renewal (renewed at most daily). Expired rows are **not deleted** (they no longer work). Deleted on account deletion, on sign-in elsewhere (old token), on the first save (old token) |
| Display name, picture choice, language, gender (from the picture), first-visit answers, last visit time, internal player number ("#0042", sequential; default names, admin) | `guests` | shown to other players; settings | while the account exists; account deletion replaces the name, clears picture, language and last visit (`services/moderation.py` `delete_account`) |
| Name changes (old → new, who changed it, when) | `name_history` | moderation | while the account exists; deleted with it |
| Game results: mode, opponents' names, scores, result, duration, Chkobbas / 7aya / bermila counts, time | `player_matches`, `player_stats`, `player_goals` (`services/stats.py`) | the player's history, stats, levels, first goals | **kept**, also after account deletion (anonymous: the name becomes "Deleted player" in other players' history) |
| Online games: players' names and ids, scores, winner | `mp_matches` | game records | **kept**; on account deletion the name becomes "Deleted player" |
| Running games, including **chat lines** (quick phrases and emoji; free text only at friends tables, `free_chat_allowed`) | in memory, and `game_rooms` (`services/game_store.py`) | the game and its chat | until the table expires: 2 to 24 hours after the last save (`ttl_seconds` 7200 or 86400 in `ui/app.py`; expired rows are deleted, `game_store.py`); on account deletion the player's chat lines are removed from live tables (`_scrub_live_rooms`) |
| Friends and friend requests | `guest_friends`, `guest_friend_requests` (`models/social.py`) | friends list, invitations | until removed by the player; deleted on account deletion |
| Public player number: 8 random digits (not derived from the id), when given | `player_numbers` (`services/player_numbers.py`) | finding friends: exact lookup only (`/api/friends/lookup`, limited to 10 per 10 min per player and 30 per IP); shown on the profile and to admins | while the account exists. On account deletion it is **retired** (`retire`): the row is deleted and only the bare number goes to `retired_numbers` (no player id, no date), so it is never given again and nothing links it to the deleted account (migration 0024 did this for earlier deletions) |
| Blocks: who blocked whom, when | `player_blocks` (`services/blocks.py`) | safety: the blocked player's friend requests, chat and emotes are dropped; no random match together | until unblocked; deleted on account deletion (both directions); moved to the kept account on a merge |
| Settings: "How to score" panel, sound on/off, volume, turn vibration, countdown ticks; when the save card was shown and how often "Not now" | `player_prefs` (`services/stats.py` `PREFS`, `services/account_prompts.py`) | settings on every device; the save card's frequency | while the account exists; deleted on account deletion |
| Daily reward: the days claimed (Tunis date), XP, time | `daily_claims` (`services/daily.py`) | the daily reward, its streak, the level | while the account exists; deleted on account deletion; moved to the kept account on a merge |
| Weekly leaderboard: per online game, whether it scores (`ranked`) and the opponents' player ids (`opp_ids`); each closed week's top 10 (rank, points, games); admin exclusions (week, player, admin, reason) | `player_matches`, `weekly_awards`, `leaderboard_weeks`, `leaderboard_exclusions` (`services/leaderboard.py`) | the public weekly leaderboard (saved accounts with 5+ games: name, picture, level, points, games), its badges, anti-farming (3 games a week per opponent; "suspicious pairs" for the admins, worked out from results only, **no IP**) | game rows: as game results (**kept**, anonymous after deletion); awards and exclusions **kept** (after deletion the podium shows "Deleted player") |
| City, **optional** (one of the 24 governorates or "diaspora"), time of the last change | `guests.city`, `guests.city_changed_at` (`services/cities.py`) | **shown publicly** on the weekly leaderboard (next to the name, and the Cities tab) | until the player removes it (Profile → Settings, one change a week); **cleared on account deletion** |
| Days played (one row per player per day) | `player_activity` (`services/activity.py`) | admin dashboard (daily active players) | 35 days (`KEEP_DAYS`), deleted as new rows are written |
| Play time per day (number of sessions, seconds; no time of day, no IP) | `player_sessions` (`services/sessions.py`) | admin dashboard (average session) | 35 days |
| Reports: reporter, reported player, reason, the reporter's text, game id; **evidence** = the last 20 chat lines and the reported name at that time | `reports` (`services/reports.py`) | moderation | the report is **kept**; the evidence is emptied after 90 days (`EVIDENCE_DAYS`, `purge_evidence`) |
| Mutes and bans (category, reason, dates, the admin); there is no separate "warning" action (`services/moderation.py`) | `sanctions` | moderation | **kept** (also after account deletion) |
| Feedback / bug reports: type, message, optional e-mail, page, browser, screen size, language, app version, game id | `feedback` (`services/feedback.py`) | fixing bugs, answering | **kept**; account deletion removes the message, the e-mail and the link to the player |
| Google / Facebook user id and e-mail (Google: only if verified), link and last sign-in times | `account_links` (`services/accounts.py`) | signing in on another device; account messages | until unlinked or account deletion |
| Recovery code: keyed hash + encrypted copy | `recovery_codes` (`services/recovery.py`) | sign-in without Google / Facebook; "show again" | until replaced, or account deletion |
| Provider photo, only if chosen: 128×128 WebP | `player_photos` (`services/accounts.py`) | the player's picture | until the player turns it off (Profile → Account, or another picture in the name popup): **deleted at once** (`use_photo(..., False)`, `ui/app.py` `_forget_provider_photo`); to use it again, they sign in with the provider again. Also deleted on unlink of that provider, admin reset, account deletion. Photos turned off before 2026-12-09 had been kept hidden; migration `0020_hidden_photos` deletes them (operator's decision, 2026-12-09) |
| Provider first name | the signed session cookie only (`ui/accounts.py` `provider_first_name`) | one nickname suggestion | the session |
| Save-card numbers: event, moment, time, **no player id** | `account_events` | our own statistics | **kept** |
| Connection quality: counts per hour (connects, disconnects by reason, reconnects, refused moves), reconnect times, per finished game (kind, disconnects, reconnects, bot took a seat), the pages' summaries (median round trip, reconnects, installed app or browser, transport), server samples (lag, memory, sockets). **No player id, no IP** (the summaries' rate limit counts the IP in memory only, `services/rate_limit.py`) | `conn_counts`, `conn_reconnects`, `conn_games`, `conn_clients`, `conn_samples` (`services/conn_health.py`) | admin "Connection health", keeping games stable on weak networks | **8 days**: older rows are deleted every hour |
| Facebook deletion requests: random code, status, time, **no player id** | `data_deletions` | Facebook's status page | **kept** |
| Audit log: time, actor, action, target player id, reason, old / new value, detail; **the admin's IP** for admin actions (players' entries: no IP) | `admin_audit` (`models/admin.py`) | security, accountability | **kept**, append-only (no code deletes it). It keeps a deleted player's former name (`delete_account` audit entry) |
| Admin accounts and sessions | `admin_sessions`, `admin_settings` (`services/admin_auth.py`) | the admin area | sessions: 30 min idle, 8 h max |
| Old `accounts` table (email, password hash): **not written by any code** (only `UPDATE` in `models/guests.py`, `services/moderation.py`) | `accounts` | none (left from an early version) | empty in production (count = 0, checked by the operator 2026-12-09) |

Players' **IP addresses are not stored** by the app: rate limits keep them in
memory only (`services/rate_limit.py`), the `client_ip()` helpers
(`ui/accounts.py`, `ui/admin.py`) only feed those limits, and the audit log
records an IP only for admin actions (`ui/admin.py`).

## 2. Server logs

- The app writes **no access log**: `serve.py` runs with `log_output=False`.
  Its own log lines don't contain IP addresses (no logger call takes
  `client_ip` or `remote_addr`; `tests/test_legal.py` checks this). With
  `log_output=False`, eventlet's WSGI server logs nothing at all
  (`LoggerNull`), so not even its error lines with the client address. Some
  lines contain a short guest id prefix (`%.8s`).
- Render keeps the app's log output, and Render's proxy sees every request
  (with the IP). Hobby workspace: logs are kept **7 days** (checked by the
  operator, 2026-12-09). The privacy policy says: server logs may contain IP
  addresses and are deleted after 7 days.

## 3. Cookies and browser storage

All are first-party. None is used for advertising, analytics or tracking.

| Name | Type | Purpose | Lifetime | Set in |
|---|---|---|---|---|
| `chk_id` | cookie, HttpOnly, SameSite=Lax, Secure in production | who the player is (random token) | 365 days, renewed daily | `ui/app.py` `_persist_guest_cookie` |
| `session` | cookie (Flask, signed, not encrypted), SameSite=Lax, Secure in production | CSRF token, a copy of the player id / name / picture, the sign-in flow (state, nonce, PKCE verifier, 10 min), pending photo offer (10 min), pending sign-in choice (10 min), provider first name, current room ids, the last 5 player numbers looked up (so "Add" works only after a search) | 365 days (`PERMANENT_SESSION_LIFETIME`) | Flask |
| `chk_lang` | cookie, SameSite=Lax | the chosen language | 365 days | `ui/app.py` `api_update_locale` |
| `chk_admin`, `chk_admin_pending`, `chk_admin_pre` | cookies, path `/admin`, HttpOnly, SameSite=Strict, Secure in production | admin sign-in (admins only) | 8 h max (30 min idle) / 5 min / 30 min | `ui/admin.py` |
| `chk_guest_token`, `chk_guest_id` | old cookies | **deleted** when seen (moved to `chk_id`) | – | `ui/app.py` |
| `chk_audio` (and the older `chk_sound`) | localStorage | sound settings | until cleared | `ui/static/js/audio.js` |
| `chk_lang` | localStorage; `chk_lang_restored` sessionStorage | restore the language once per tab | until cleared / the tab | `ui/static/js/i18n.js` |
| `chk_toasts` | localStorage | notifications on/off | until cleared | `ui/templates/index.html`, `play.html` |
| `chk_qc_muted` | localStorage | quick-chat sounds muted | until cleared | `play.html`, `team_online.html` |
| `chk_home:<player id>` | localStorage | the home page's last choices (1v1/2v2, level) | until cleared | `index.html` |
| `chk_dismissed_announcements` | localStorage | announcements already closed | until cleared | `ui/static/js/notices.js` |
| `chk_music_pos:…` | sessionStorage | where the music was, between pages | the tab | `ui/static/js/music.js` |
| `chk_guest_token`, `chk_guest_id` | localStorage (old version) | sent once to move the player, then **deleted** | – | `partials/guest_persist.html` |

**Strictly necessary?** `chk_id`, `session` and the admin cookies are needed
for the service the player asks for (playing as the same player, security).
The others only store choices the player made (language, sound,
notifications, the home page's mode). They are kept on the player's own
device and read by nobody else, so they count as needed for the service as
well, to remember what the user asked for (§ 25 Abs. 2 Nr. 2 TDDDG). No
cookie or storage key is set by a third party. The operator confirmed this
reading (2026-12-09): all are strictly necessary, so there is no consent
banner.

## 4. External services

| Service | What it gets | When | Location / basis |
|---|---|---|---|
| **Render** (hosting) | every request (IP, browser, the page), the app's logs | always | Render Services, Inc., USA. Region of this service: Frankfurt (EU), checked by the operator in the dashboard (2026-12-09); `render.yaml` sets `region: frankfurt`. Transfers to the USA (all three, operator's decision 2026-12-09): EU-U.S. Data Privacy Framework where the provider is certified, otherwise the EU Standard Contractual Clauses in its DPA. Logs: 7 days (Hobby workspace) |
| **Neon** (database, Postgres) | all stored data (section 1) | always | AWS Europe Central 1 (eu-central-1), Frankfurt, checked by the operator (2026-12-09). Neon Inc., USA: Transfers to the USA (all three, operator's decision 2026-12-09): EU-U.S. Data Privacy Framework where the provider is certified, otherwise the EU Standard Contractual Clauses in its DPA |
| **Sentry** (error tracking) | the error, stack trace, release, route (no query string), browser name; never names, ids, tokens, e-mails, IPs, cookies or bodies (`services/errors.py` `scrub`, `partials/error_tracking.html`). The **browser sends its errors directly to Sentry**, so Sentry sees the player's IP when it receives one | only if `SENTRY_DSN` is set; browser errors only | EU data region, checked by the operator, who switched off IP address storage in the project settings (2026-12-09). Functional Software, Inc., USA: Transfers to the USA (all three, operator's decision 2026-12-09): EU-U.S. Data Privacy Framework where the provider is certified, otherwise the EU Standard Contractual Clauses in its DPA |
| **Uptime monitor: Better Stack** (operator, 2026-12-09) | nothing about players: it calls `/health` (no guest is created there), so no personal data | every few minutes | named on the privacy page as receiving no personal data |
| **Google** (sign-in) | the browser goes to Google when the player presses "Continue with Google"; the server calls `oauth2.googleapis.com` (code → token) and `www.googleapis.com/oauth2/v3/certs` (keys); downloads the photo from `*.googleusercontent.com` only if the player chooses it | only when used | Google Ireland / Google LLC, separate controller for its sign-in |
| **Facebook / Meta** (sign-in, data deletion) | the browser goes to Facebook when the player presses "Continue with Facebook"; the server calls `graph.facebook.com` (token, `debug_token`, `/me`); photo from `*.fbcdn.net` / `*.fbsbx.com` only if chosen; Meta calls our deletion URL | only when used | Meta Platforms Ireland, separate controller for its sign-in |
| **Fonts** | **none any more**: Cinzel, Inter, Caveat and IBM Plex Sans Arabic are served from this site (`ui/static/fonts`, `css/fonts.css`, `css/fonts-arabic.css`, this branch). Before, every page loaded them from Google Fonts (`fonts.googleapis.com` / `fonts.gstatic.com`) | – | – |
| Scripts | none from other hosts: socket.io, i18next and Sentry's SDK are in `ui/static/js/vendor/` | – | – |
| Links the player may click | `wa.me` (WhatsApp share of an invitation link), the in-app "open in browser" | only on a click | – |

No e-mail is sent by the app (no mail code). No ads, no analytics, no
tracking pixel, no data sold.

## 5. Account deletion

**"Delete my account"** (Profile → Account, `ui/app.py`
`api_delete_account`, typed confirmation "DELETE") and an admin's deletion
on request both call `services/moderation.py` `delete_account`.

- **Removed:** name (→ "Deleted player"), picture, language, last visit,
  sign-in tokens (the cookie stops working), Google / Facebook links and
  e-mails, recovery code, stored photo, friends and friend requests (both
  directions), blocks (both directions: the player's and those set on
  them), name history, city, days played, daily-reward days, play time, settings, feedback
  messages and e-mails, the player's chat lines in live tables and in report
  evidence, the texts of reports they wrote. The player's name is also
  replaced in other players' history. The public player number is
  retired: lookups no longer find it and it is never given again.
- **Kept:**
  - the guest row (empty, `deleted_at`);
  - the player's own results and totals (anonymous);
  - first goals;
  - weekly leaderboard awards (top 10 of past weeks) and admin exclusions;
  - mutes and bans;
  - reports (without their texts);
  - the retired player number alone (`retired_numbers`: no player id, no
    date), so it is never reused;
  - the audit log entry of the deletion, **with the former name**.

**Facebook data deletion callback** (`ui/accounts.py`
`facebook_data_deletion`) calls
`accounts.unlink(..., by="facebook")` when the account has another method
(Google or a recovery code): only the Facebook link, its e-mail and a
Facebook photo are deleted, and the status page says "unlinked". When
Facebook was the only method, it calls `delete_account` instead (as above).
Either way it then stores a random code and a status for the status
page.

## 6. Not in the code

- **Age:** no check. The terms say 16+ (younger players need a parent's
  permission).
- **Payments, prizes, money:** none.
- **Profiling, automated decisions:** none. Matchmaking only pairs players
  who are waiting; moderation actions are taken by admins.
- **Export of a player's data (portability):** no button. On request, by
  e-mail.

## 7. Supervisory authority

The operator lives in Passau, Bavaria. Authority for private controllers there:
Bayerisches Landesamt für Datenschutzaufsicht (BayLDA), Promenade 18, 91522
Ansbach, Germany, www.lda.bayern.de (privacy policy, "Your rights").
