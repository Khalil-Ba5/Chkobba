# Database

- **Production:** Postgres, from the `DATABASE_URL` environment variable.
  On Render (the `RENDER` variable is set), the app refuses to start
  without it, with a clear error in the deploy log, and it never opens a
  local SQLite file: all data is in Postgres.
- **Local development and tests:** a SQLite file (`chkobba_games.db`, or
  the `CHKOBBA_DB_PATH` path). Nothing to install.

The tables are created, and new migrations applied, every time the app
starts (`models/db.py`, `models/migrations.py`). A deploy therefore
migrates the database by itself. Migrations only add things; two app
processes starting at once take turns (a Postgres advisory lock).

The code talks to both databases through `models/dbapi.py`. The Postgres
driver is `pg8000`, which is pure Python, so it works with eventlet
without blocking the other players.

Running games are saved too, in the `game_rooms` table, after every
change, and loaded again when the app starts: a deploy or a crash no longer
ends the games in progress (`services/game_store.py`,
`services/game_restore.py`). A finished or expired room's row is deleted.
`CHKOBBA_PERSIST_GAMES=0` turns this off (games then live in memory only).

## Connect a Neon database on Render (6 steps)

1. Sign in at https://neon.tech and create a project. Under **Region**,
   choose an EU region: **AWS Europe Central 1 (Frankfurt)**. Use Postgres 16
   or newer.
2. On the project page, click **Connect**. Pick the database (`neondb`)
   and the role. Copy the connection string (it starts with
   `postgresql://` and ends with `?sslmode=require`). Keep it secret: it
   contains the password.
3. In the Render dashboard, open the `chkobba-app` service, then
   **Environment**.
4. Add a variable named `DATABASE_URL` and paste the connection string as
   its value.
5. Click **Save, rebuild and deploy**.
6. In the deploy log, check for `database: Postgres ep-….neon.tech:5432/neondb`
   and `migration applied: …` lines, then open the site. On later deploys
   only new migrations run.

Neon puts an idle database to sleep. The first request after a pause can
take a second or two while it wakes up; the app reconnects by itself.

## Run the tests against Postgres (Docker)

The tests normally use SQLite. To run the same suite on Postgres, start a
throw-away Postgres in Docker and point the tests at it with
`CHKOBBA_TEST_DATABASE_URL`. The tests **empty that database's schema** at
the start of the run, so never use a real database here. A plain
`DATABASE_URL` is ignored by the tests, and a non-local host is refused.

```
docker run -d --name chkobba-pg -e POSTGRES_USER=chkobba -e POSTGRES_PASSWORD=chkobba ^
    -e POSTGRES_DB=chkobba -p 127.0.0.1:54329:5432 postgres:16-alpine

set CHKOBBA_TEST_DATABASE_URL=postgresql://chkobba:chkobba@127.0.0.1:54329/chkobba
venv\Scripts\python -m pytest -q
set CHKOBBA_TEST_DATABASE_URL=

docker rm -f chkobba-pg        (when done)
```

In Git Bash, use `CHKOBBA_TEST_DATABASE_URL=postgresql://… venv/Scripts/python -m pytest -q`.
