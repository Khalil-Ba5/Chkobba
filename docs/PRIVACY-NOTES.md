# Privacy notes (for the privacy policy)

What Chkobba keeps about people, how long, and why. Facts from the code, to
copy into the privacy policy in your own words.

## Players

| Data | Where | How long | Why |
|---|---|---|---|
| A random player id and a sign-in token, in the `chk_id` cookie | browser, `guest_tokens` table | until the player clears cookies, or the account is deleted | to recognise the same player (there are no accounts or passwords) |
| Display name, picture choice, language | `guests` table | while the account exists | shown to other players |
| Name changes (old name → new name, who changed it) | `name_history` | while the account exists; deleted with the account | moderation (offensive names) |
| Last visit time, and one row per day played (`player_activity`) | `guests.last_seen_at`, `player_activity` | daily rows: 35 days | dashboard numbers (daily active players) |
| Game results (score, opponents' names, duration) | `player_matches`, `player_stats`, `mp_matches` | kept | the player's history and statistics, and other players' history |
| Chat messages in a game | the live game only (game store) | until the room expires (2 to 24 hours) | the chat itself; also see reports |
| Reports a player makes or receives | `reports` | the report is kept; its evidence (the game's last chat lines and the reported name at that time) is **deleted after 90 days** | moderation |
| Bans and mutes (category, dates, the admin's note) | `sanctions` | kept | moderation |

- **IP addresses of players are not stored.** No table or log written by the
  app holds a player's IP. (The hosting provider, Render, may keep its own
  request logs.)
- No device fingerprinting. A ban is tied to the player id in the cookie.

## Admins

- The admin area uses its own cookie, `chk_admin` (plus `chk_admin_pending`
  and `chk_admin_pre` during sign-in), only on `/admin`, HttpOnly,
  SameSite=Strict, Secure in production. A session ends after 30 minutes
  without activity and after 8 hours at most.
- **The audit log** (`admin_audit`) records every admin sign-in attempt
  (success or failure) and every admin action, with the time, the admin,
  the target, the reason, the old and new values and **the admin's IP
  address**. This is the only place where IP addresses are stored. The log
  cannot be changed or deleted from the app.

## Account deletion (GDPR erasure, done by an admin on request)

Removed: the name (replaced by "Deleted player"), the picture, the
language, the sign-in tokens (the cookie stops working), friends and friend
requests, name history, daily activity rows, the player's chat lines in
live games and in report evidence, and the texts of reports they wrote.

Kept, without the name: game results, so other players' history and totals
stay correct (their opponent shows as "Deleted player"); bans, mutes and
reports about the account (moderation records); the audit log entry of the
deletion.

## Retention jobs

- Report evidence: emptied 90 days after the report (`services/reports.py`,
  `purge_evidence`, run on every new report and every visit to the admin
  reports queue).
- Daily activity rows: older than 35 days are deleted as new rows are
  written (`services/activity.py`).
