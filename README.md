# Chkobba

The Tunisian card game, online: solo against bots, 1v1 and 2v2 with friends
or strangers. Flask + Flask-SocketIO (eventlet).

## Run it locally

```
python -m venv venv
venv\Scripts\pip install -r requirements.txt
venv\Scripts\python ui\app.py
```

Locally the app uses a SQLite file (`chkobba_games.db`, or `CHKOBBA_DB_PATH`).
In production it uses Postgres through `DATABASE_URL`: see `docs/DATABASE.md`.

## Checks

```
venv\Scripts\python -m pytest -q                                          # tests (SQLite)
venv\Scripts\python -m ruff check --select E9,F ui engine models services tests tools
venv\Scripts\python tools\check_locales.py                                # translations
```

The same tests against Postgres: `docs/DATABASE.md`.

## Commit safety (pre-commit hook)

A git hook in `.githooks/pre-commit` runs the lint and the test suite before
every commit and blocks the commit if either fails. Turn it on once per clone:

```
git config core.hooksPath .githooks
```

It takes about a minute. `git commit --no-verify` skips it; use that only in
an emergency.

## Docs

- `docs/DATABASE.md`: Postgres (Neon) on Render.
- `docs/ADMIN.md`: the admin area and its sign-in.
- `docs/PRIVACY-NOTES.md`: what is stored and for how long.
- `REPORT.md`: what each piece of work changed, and why.
