# Operations

How to watch the live game: error tracking (Sentry), uptime alerts (`/health`),
player metrics and feedback (admin area).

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
