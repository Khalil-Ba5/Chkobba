# Operations

How to watch the live game: error tracking (Sentry), uptime alerts (`/health`),
player metrics and feedback (admin area). Also: the rule for database
migrations during a deploy, and what keeps the Neon database awake.

## Database migrations during a deploy

A Render deploy starts the new version, switches traffic to it, then stops
the old one. During that overlap, a few seconds long, **both versions run on
the same database**, and the new one has already run its migrations
(`models/migrations.py`, at start). So every migration must leave the
database usable by the version before it:

- **Add, never change.** New tables, and new columns that are nullable or
  have a default, are fine. The old code names its columns, so it ignores
  them. Use `_add_column` and `IF NOT EXISTS`.
- **Remove only in a later deploy.** To rename or drop a column or table,
  or to make a column `NOT NULL` without a default:
  1. deploy code that no longer reads or writes it;
  2. drop it in a later deploy, once no running version uses it.
- **Never change what an existing column means.** If its meaning changes,
  add a new column instead.
- **Keep it quick.** A migration runs while players are playing. Adding a
  column with a constant default is instant on Postgres 11+; a backfill of
  a large table is not. Do big backfills in small batches, in the
  background.

The migrations for the deploy handoff (0033 `version`, 0034 `owner` and
`lease_until`, 0035 `wanted_at` and `wanted_by` on `game_rooms`) only add
columns. The version before them keeps working. That old version does not
take part in the handoff, though, so the deploy that first brings them in
gets no protection from it. Every deploy after that does.

## Error tracking (Sentry)

The app sends errors to Sentry only when the `SENTRY_DSN` environment variable
is set. Without it nothing is loaded and nothing is sent.

What is sent: the error and its stack trace (without local variables), the
release (`chkobba@<commit>`), the environment (`production` on Render), the
page address without its query string, and the browser name.

What is never sent: player names, guest ids, tokens, chat text, e-mail
addresses, IP addresses, cookies, other headers or request bodies.
`services/errors.py` (server) and `ui/templates/partials/error_tracking.html`
(browser) remove them from every event before it leaves.

Covered: unhandled exceptions in pages and API calls, errors in Socket.IO
handlers, anything the server logs as an error (`logger.exception`), and
JavaScript errors on every player page. The admin pages report through the
server only (their Content-Security-Policy allows no outside scripts).

### Setup (once)

1. Create a free account at <https://sentry.io> (the Developer plan is free).
   When asked for the data region, pick **EU** (Frankfurt).
2. **Create a project** → platform **Flask**, name `chkobba`. Sentry shows a DSN
   such as `https://abc123@o123456.ingest.de.sentry.io/789`. One project and one
   DSN cover both the server and the browser.
3. Turn off IP address collection. In the project, go to **Settings → Security & Privacy**:
   - turn on **Prevent Storing of IP Addresses**;
   - keep **Data Scrubber** on.
   The app never sends IPs, but Sentry's own servers can see the browser's
   address when it sends an error.
4. In the Render dashboard, open `chkobba-app` → **Environment** and add:
   - `SENTRY_DSN` = the DSN from step 2;
   - optional: `SENTRY_ENVIRONMENT` = `production` (this is already the default on Render).
   Save; Render redeploys.
5. Check: the deploy log shows `error tracking: Sentry on (production, chkobba@<commit>)`.
6. Get alerts on your phone: install the Sentry app, or go to **Alerts → Create Alert →
   Issues**, choose "A new issue is created", and send it to your e-mail.

To turn it off, delete `SENTRY_DSN` and redeploy.

The release is the deployed commit (`RENDER_GIT_COMMIT`, first 12 characters),
so each error shows which deploy it came from.

## What keeps the Neon database awake

Neon (Free plan) stops the database compute after 5 minutes without
activity, and you pay compute hours only while it runs. Neon's docs (Dec
2026) say that new connections and periodic background jobs keep it from
stopping. They do not say whether an idle open connection or a `LISTEN`
session does, so the app avoids both.

**Measured** (`tools/perf/idle_db.py`, every statement the database got
while nobody played):

| | before | after |
|---|---|---|
| Fresh start, nobody there, statements per 5 min | 66 | **0** |
| After the last game, statements per 5 min | 688 | burst, then 0 |

The "burst" is the game ending: counts at +30 s, the forfeit at the end of
the reconnect window (+30 s or +90 s), the last counts a minute later. One
more write comes when the stale-game sweeper ends the abandoned game, 15
minutes after the last activity. **Neon can stop about 20 minutes after the
last player leaves.** Before, it never stopped.

What the app does when nobody is connected:
- **Room store:** it renews no lease, looks for no handoff request and
  lists no saved rooms. It does these only while it holds a game and
  someone is connected (`PersistentGameStore.busy`). While players play,
  the compute is awake anyway.
- **Connection health:** it writes a minute only if someone was connected,
  saves were waiting, or the event loop lagged 100 ms or more. Old rows are
  pruned with the next real write, not on a timer.
- **Connection pool:** a pooled connection unused for 60 s is closed.

**Watch out: the uptime check.** `/health` runs a database query. A
monitor that calls it every 5 minutes (below) keeps Neon awake 24/7, or
nearly so. Choose:
- keep it, if knowing that the database is down is worth the compute hours;
- or check every 10 minutes or more, so Neon can stop between checks.

To see it yourself: in the Neon console, the project's **Branches** page
shows the compute's state. It turns **Idle** about 5 minutes after the last
statement.

## Uptime: `/health`

`GET /health` answers `200` with `{"status": "ok", "database": "ok", "version": …, "ms": …}`
when the app is running and the database answers a query, and `503` with
`"database": "error"` when it does not. It sets no cookie, creates no guest,
is never cached, and does not count as an active player.

Try it: `https://<your-app>.onrender.com/health`.

### A free alert on your phone (UptimeRobot)

1. Sign up at <https://uptimerobot.com> (the Free plan checks every 5 minutes).
2. Install the **UptimeRobot** app on your phone and sign in, so you get push
   notifications. E-mail alerts work too.
3. **+ New monitor**:
   - Monitor type: **HTTP(s)**.
   - Friendly name: `Chkobba`.
   - URL: `https://<your-app>.onrender.com/health`.
   - Monitoring interval: 5 minutes.
4. Under **Integrations & Team**, tick your e-mail and the mobile app, then
   **Create monitor**.
5. Check it: the monitor turns green ("Up") within a few minutes.

UptimeRobot treats any `5xx` (our `503`), a timeout or no answer as "Down".
It alerts you when the site goes down and again when it is back up.

Better Stack (<https://betterstack.com/uptime>) works the same way: create
a monitor with the type "URL returns HTTP status 2xx", set the URL to `/health`, and turn
on push notifications in its phone app. Its free plan checks every 3 minutes.

Note: on Render's free plan the service sleeps after 15 minutes without
visits. A check every 5 minutes keeps it awake, so the first visitor no
longer waits for it to start. That uses more of the free plan's monthly
hours; on a paid plan it makes no difference.
