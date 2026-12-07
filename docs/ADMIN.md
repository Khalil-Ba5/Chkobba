# Admin area

The admin area lives at `/admin`. It exists only when the owner account is
configured. Without it, every `/admin` URL answers 404 and nothing links to it.

## Set up the owner account

1. On your own computer, in the project folder, run:

   ```
   venv\Scripts\python tools\admin_setup.py
   ```

   It asks for a username and a password (at least 12 characters, typed twice,
   not shown). Nothing is stored or sent anywhere.
2. Scan the QR code it prints with Google Authenticator, Microsoft
   Authenticator or Aegis. If you can't scan it, type the key it shows by hand
   (time-based, 6 digits). Check that the app shows the code the script prints.
3. Copy the three lines it prints into the server's environment variables:
   - `ADMIN_USERNAME`
   - `ADMIN_PASSWORD_HASH` (an argon2id hash, starting with `$argon2id$`)
   - `ADMIN_TOTP_SECRET`
4. Restart the app, open `/admin/login`, enter the username and password,
   then the 6-digit code from the app.

The account lives in the environment, so it survives any database reset.

- **New password or new phone:** run the script again and replace the values.
- **Lost phone:** replace `ADMIN_TOTP_SECRET` the same way. There is no
  recovery code; whoever can change the server's environment is the owner.

## Signing in

- **Two steps:** password, then a 6-digit code. The code is required and
  can't be skipped. Each code works only once.
- **One error message:** any failure says only "Invalid login", whether the
  username, the password or the code was wrong.
- **Lockout:** 5 failures in 15 minutes from one IP, or for one username,
  lock further attempts for the rest of that window. A locked attempt also
  says "Invalid login". Wait 15 minutes.
- **Audit log:** every attempt is recorded, with the IP.
- **Session:** it ends after 30 minutes without activity, 8 hours after
  sign-in, or at "Log out".
- **Cookie:** the session cookie `chk_admin` is separate from the players'
  cookies. It is HttpOnly, SameSite=Strict, Secure in production, and only
  sent to `/admin`.

## Roles

A session carries a role. Today the only account is the owner, who may do
everything. A "moderator" role is already defined, with fewer permissions:
view, rename, mute, ban and handle reports, but no account deletion, no game
ending, no settings, no announcements and no maintenance. The server checks
the permission on every action (`PERMISSIONS` in `services/admin_auth.py`).

## Old cleanup endpoint

`POST /admin/cleanup` (header `X-Admin-Token: $ADMIN_TOKEN`) still removes
finished rooms older than an hour. Without the right token it answers 404.
