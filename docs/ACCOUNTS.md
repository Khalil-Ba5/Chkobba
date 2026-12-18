# Saved accounts: Google, Facebook, recovery code

Players start as guests (the `chk_id` cookie). They can **save their
progress** with Google, Facebook or a recovery code, then get the same account
back on any other browser. Apple is prepared but off.

Each provider turns on by itself when its two environment variables are set.
Without them its button is hidden, and the recovery code still works.
Replace `<site>` below with your public address, for example
`chkobba.onrender.com` or your own domain.

## 1. Google (Google Cloud Console)

1. Go to <https://console.cloud.google.com/>, then create a project (or pick
   one), for example "Chkobba".
2. Go to **APIs & Services → OAuth consent screen** (now called **Google Auth
   Platform → Branding**):
   - User type: **External**.
   - App name: Chkobba. Add a support email and a logo (optional).
   - App domain: home page `https://<site>/`, privacy policy
     `https://<site>/privacy`, terms `https://<site>/terms`.
   - Authorised domains: `<site>` (for onrender.com, `onrender.com`).
   - Data access (scopes): `openid`, `.../auth/userinfo.email` and
     `.../auth/userinfo.profile`. These three need no Google review.
3. Go to **Audience**, then press **Publish app** (status "In production").
   While it stays in "Testing", only the test users you list can sign in.
4. Go to **Clients → Create client**:
   - Application type: **Web application**.
   - Authorised redirect URI: `https://<site>/auth/google/callback`.
     For local tests, also add `http://localhost:5000/auth/google/callback`.
   - Leave "Authorised JavaScript origins" empty: the site doesn't use it.
5. Copy the **Client ID** and the **Client secret** into Render (see 3. below).

## 2. Facebook (Meta for Developers)

1. Go to <https://developers.facebook.com/apps>, then **Create app** → use
   case **"Authenticate and request data from users with Facebook Login"** →
   type **Consumer**. Name: Chkobba.
2. Go to **App settings → Basic**:
   - Privacy Policy URL: `https://<site>/privacy`.
   - Terms of Service URL: `https://<site>/terms`.
   - **User data deletion**: choose "Data deletion callback URL" and enter
     `https://<site>/auth/facebook/data-deletion`.
   - App icon (1024×1024) and category (Games).
   - App domains: `<site>`.
   - Copy the **App ID** and the **App secret**. The secret is under "Show".
3. Go to **Use cases → Authentication → Customize → Settings** (Facebook Login
   settings):
   - Valid OAuth Redirect URIs: `https://<site>/auth/facebook/callback`.
   - Client OAuth login: Yes. Web OAuth login: Yes. Enforce HTTPS: Yes.
     Strict mode for redirect URIs: Yes.
   - Login with the JavaScript SDK: No (the site doesn't use it).
4. Go to **Use cases → Authentication → Permissions**: `public_profile` and
   `email` only. Both are allowed without App Review.
5. Switch the app from **Development** to **Live** (the switch at the top of
   the page; Meta checks the privacy policy URL first). While it is in
   Development, only people with a role in the app can sign in.
   **The Facebook buttons stay hidden until you also set `FACEBOOK_LOGIN_LIVE=1`**
   (Render → Environment). Set it only once the app is Live; with the App ID and
   the App secret alone, the sign-in sheet, the save prompts and Settings →
   Account show Google only, and `/auth/facebook` answers "unavailable".
6. Check the data deletion callback: remove the app from a test Facebook
   account (Settings → Apps and websites → Remove). Facebook calls the URL.
   If the player also saved with Google or a recovery code, only Facebook is
   unlinked (its id, email and photo deleted). Otherwise the whole account is
   erased. Either way, the status page
   `https://<site>/auth/facebook/deletion/<code>` shows the confirmation code.

## 3. Render (environment variables)

Go to **Dashboard → your web service → Environment**, then add:

| Variable | Value | Needed for |
|---|---|---|
| `GOOGLE_CLIENT_ID` | the Client ID (ends in `.apps.googleusercontent.com`) | Google |
| `GOOGLE_CLIENT_SECRET` | the Client secret | Google |
| `FACEBOOK_APP_ID` | the App ID | Facebook |
| `FACEBOOK_APP_SECRET` | the App secret | Facebook and the data deletion callback |
| `FACEBOOK_LOGIN_LIVE` | `1` | showing the Facebook buttons (only once the Meta app is Live) |
| `PUBLIC_BASE_URL` | `https://<site>` (no trailing slash) | the redirect URIs and the invite links (always https, never the request's scheme). Only needed with a custom domain: without it, Render's own `RENDER_EXTERNAL_URL` is used |
| `RECOVERY_CODE_KEY` | a long random string, e.g. the output of `python -c "import secrets; print(secrets.token_urlsafe(48))"` | the recovery codes. Without it, `SECRET_KEY` is used |

Then press **Save, rebuild and deploy**.

- **Never change `RECOVERY_CODE_KEY` once players have codes**: every code
  would stop working. If it is not set, the same is true of `SECRET_KEY`.
  Players would then need to sign in with Google or Facebook and make a new
  code.
- The redirect URI is always built from `PUBLIC_BASE_URL` or
  `RENDER_EXTERNAL_URL`, never from the request's Host header. It must match
  the URI registered at Google and Meta character for character.
- Locally, without these variables, the redirect URI is
  `http://localhost:<port>/...` or `http://127.0.0.1:<port>/...`; no other
  host is accepted.

## 4. Sign in with Apple (prepared, not enabled)

What is already there:

- `account_links.provider` accepts `'apple'`. The `Apple` method label exists
  in all three languages, and the button macro has a slot for it.
- `services/oauth.py` has `apple_enabled()`, which always returns False today,
  plus the `enabled` / `auth_url` / `finish` registry. A third provider only
  needs its own `apple_auth_url` and `apple_finish`.

What enabling it will need:

- An Apple Developer account (paid). In it, create a **Services ID** (this is
  the client id), a **Sign in with Apple key** (.p8, ES256), and the Team ID
  and Key ID.
- Environment variables: `APPLE_CLIENT_ID`, `APPLE_TEAM_ID`, `APPLE_KEY_ID`,
  `APPLE_PRIVATE_KEY`.
- Code:
  - An ES256 signature for the client secret (a short JWT, renewed at least
    every 6 months).
  - ID token checks like Google's (Apple's JWKS, issuer
    `https://appleid.apple.com`).
  - `response_mode=form_post`: Apple returns to the callback with a
    cross-site **POST**, so the session cookie (SameSite=Lax) is not sent.
    The flow's state must then travel in a short-lived cookie of its own
    (SameSite=None; Secure).
- Apple gives the email (often a relay address) and the name **only on the
  first sign-in**.

## How it works (for developers)

- **One account = one guest id.** Saving a guest adds a row to
  `account_links` (provider + the provider's user id + email), or a
  recovery code. Stats, history, friends and name do not move. When a guest
  becomes saved, this browser gets a new identity token and the old one is
  revoked.
- **Signing in elsewhere** (`ui/accounts.py` `sign_in`) switches the browser
  to the saved account: new token, old one revoked, fresh session.
  - If this browser's guest has finished games, the player chooses first:
    **Keep the saved account** (the guest's games stay on the guest, which is
    not deleted), or **Merge** (`services/accounts.merge`: games, stats,
    first goals, friends and settings combined; the saved account's name and
    picture kept).
- **Google:** authorization code flow with PKCE (S256), `state` and `nonce`.
  The ID token's RS256 signature, issuer, audience, expiry and nonce are
  checked on the server against Google's published keys.
- **Facebook:** server-side code flow with `state`. The token is checked
  with `debug_token` (it must be for this app), and Graph calls carry
  `appsecret_proof`.
- **No provider token is kept.** Access tokens and ID tokens are used once
  during the callback, then dropped.
- **Security:**
  - Every POST carries the CSRF token: the start buttons are forms, and the
    APIs send it in JSON.
  - Return paths are allowlisted (`NEXT_PATHS`).
  - Rate limits (in memory, never stored): `auth`, `recovery_ip`,
    `recovery_all` and `recovery_new` in `services/rate_limit.py`.
  - Audit entries (admin = `player`, no IP): `account_link`,
    `account_unlink`, `account_signin`, `account_merge` and
    `recovery_code_*`.
- **When to ask** (`services/account_prompts.py`):
  - The home card appears after the 3rd game, Level 2, the first win or the
    first Chkobba. Never before the first game or while a game is on. At most
    once every 3 days, and never again after 3 "Not now".
  - Adding or accepting a friend needs a saved account, and so does a place
    on the weekly leaderboard (`account_required(gid, "leaderboard")`,
    services/leaderboard.py): guests see "Save your progress to enter the
    leaderboard" with the save button (moment "leaderboard").
  - In Facebook, Messenger, Instagram and WhatsApp's own browsers, Google
    refuses to sign in: its button is disabled, with "Open in browser" and
    "Copy link".
- **Numbers:** the admin dashboard → "Saving progress" shows how often the
  card was shown, how many "Not now", and how many saves, by moment.
- **Tests:** `tests/test_accounts.py`, `test_oauth_google.py`,
  `test_oauth_facebook.py`, `test_recovery.py`, `test_signin.py`,
  `test_account_prompts.py` and `test_account_security.py`. All providers are
  faked: no test calls Google or Facebook.
