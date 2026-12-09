# Privacy notes (for the privacy policy)

What Chkobba keeps about people, how long, and why. Facts from the code, to
copy into the privacy policy in your own words.

The full fact sheet behind the published pages (`/privacy`, `/terms`,
`/impressum`) is [LEGAL-FACTS.md](LEGAL-FACTS.md), with cookies, external
services and the open **[VERIFY]** points. Fonts are self-hosted
(`ui/static/fonts/`): the browser contacts no font or script CDN.

## Players

| Data | Where | How long | Why |
|---|---|---|---|
| A random player id and a sign-in token, in the `chk_id` cookie | browser, `guest_tokens` table | until the player clears cookies, or the account is deleted | to recognise the same player (there are no passwords) |
| Display name, picture choice, language | `guests` table | while the account exists | shown to other players |
| Name changes (old name → new name, who changed it) | `name_history` | while the account exists; deleted with the account | moderation (offensive names) |
| Last visit time, and one row per day played (`player_activity`) | `guests.last_seen_at`, `player_activity` | daily rows: 35 days | dashboard numbers (daily active players) |
| Game results (score, opponents' names, duration) | `player_matches`, `player_stats`, `mp_matches` | kept | the player's history and statistics, and other players' history |
| Chat messages in a game | the live game only (game store) | until the room expires (2 to 24 hours) | the chat itself; also see reports |
| Reports a player makes or receives | `reports` | the report is kept; its evidence (the game's last chat lines and the reported name at that time) is **deleted after 90 days** | moderation |
| Bans and mutes (category, dates, the admin's note) | `sanctions` | kept | moderation |

## Saved accounts (Google, Facebook, recovery code)

Saving is optional: nothing below exists for a player who never saves.

| Data | Where | How long | Why |
|---|---|---|---|
| Google or Facebook **user id** (a number the provider gives our app) and **email address** (Google: only if Google says it is verified) | `account_links` | until the method is unlinked, or the account is deleted | to sign the same player in on another device; the email for account messages and to help someone who lost access |
| Last sign-in time per method | `account_links` | same | support |
| Recovery code: a keyed hash (to find the account) and an encrypted copy (to show it again on request) | `recovery_codes` | until a new code replaces it, or the account is deleted | signing in without Google or Facebook |
| Provider photo, **only if the player chooses "Use my photo"**: downloaded once, resized to 128×128 WebP, stored by us | `player_photos` | until the method is unlinked, an admin resets the picture, or the account is deleted. Turning it off (or choosing another picture) deletes it at once; to use it again, the player signs in with the provider again | the player's picture |
| Provider first name | the signed session cookie only (not in the database) | the session | suggested once as a nickname; never shown on its own |
| Counts of the "save your progress" card (shown, "Not now", saved), by moment | `account_events` (no player id) | kept | our own numbers |
| When the card was last shown to this player, and how many "Not now" | `player_prefs` | while the account exists | at most once every 3 days, never after 3 "Not now" |

- **Never stored:** the provider's access token, ID token or refresh token
  (used once during sign-in, then dropped), the full name, the friends list,
  any other profile field. Facebook is asked for `public_profile` and `email`
  only; Google for `openid`, `email`, `profile`.
- **Never shown publicly:** the email (the player's own profile shows it
  masked, a•••@gmail.com), the provider name or photo (unless chosen).
- **Sent to Google / Facebook:** nothing, other than the sign-in redirect the
  player starts (and, for Facebook, the server's check of the token).
- **Merging two accounts** moves the games, stats, friends and settings of
  this browser's guest into the saved account; the guest record stays, empty,
  marked `merged_into`, and its sign-in tokens are deleted.
- **Facebook data deletion request** (Facebook → Settings → Apps → Remove):
  Facebook calls `/auth/facebook/data-deletion`.
  - If the account also has another method (Google or a recovery code), only
    what came from Facebook is deleted: the Facebook user id, the email stored
    with it (an email from Google is stored with the Google link and stays),
    and the photo if it came from Facebook. The account, its name, games and
    friends stay, saved with the other method. The audit log records the
    unlink (admin = `facebook`).
  - If Facebook was its only method, the whole account is erased exactly as by
    "Delete my account" (below).
  - Either way, a random confirmation code, the status (`unlinked`, `done` or
    `not_found`) and the time are kept in `data_deletions` (no player id), for
    the status page.
- **Audit log entries for players** (`admin_audit`, admin = `player`): saving
  with a method, unlinking, signing in on another browser, merging, recovery
  code created / renewed / shown, wrong or rate-limited recovery code tries.
  **No IP address** in these.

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

## Account deletion (GDPR erasure)

Done by the player (Profile → Account → Delete my account), by an admin on
request, or by a Facebook data deletion request when Facebook was the account's
only method (see above). The same erasure in all three.

Removed: the name (replaced by "Deleted player"), the picture, the
language, the sign-in tokens (the cookie stops working), the linked Google /
Facebook ids and emails, the recovery code, the stored photo, friends and
friend requests, name history, daily activity rows, the player's chat lines in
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
