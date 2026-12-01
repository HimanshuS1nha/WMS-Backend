# Warehouse Management System API

Django REST Framework API for a 5 x 5 automated pallet warehouse. A1 is the transfer location and the other 24 cells hold pallets. A single shuttle carries pallets between them. The API handles login, roles, loading, unloading, the movement log and a 7-day occupancy dashboard.

Hosted API: https://wms-backend-ca0r.onrender.com

Health check: https://wms-backend-ca0r.onrender.com/health/ returns `{"status":"ok"}` once the database answers.

The hosted API runs on Render's free tier. The first request after 15 minutes of no traffic can take up to a minute. See [Limitations](#limitations).

## Demo accounts

| Role | Username | Can do |
| --- | --- | --- |
| Admin | `demo_admin` | Everything, including user administration and Django admin at `/admin/` |
| Auditor | `demo_auditor` | View the map, pallets and shuttle, plus the dashboard and movement log. Cannot load or unload. |
| Technician | `demo_technician` | View the map, pallets and shuttle, and load and unload. No dashboard or movement log. |

Passwords are not in this repo. The hosted passwords are shared separately with the submission. For a local run you choose your own through the `EVAL_*` variables (see [Environment variables](#environment-variables)).

Log in with:

```bash
curl -X POST https://wms-backend-ca0r.onrender.com/api/auth/login/ \
  -H "Content-Type: application/json" \
  -d '{"username": "demo_admin", "password": "<password>"}'
```

The response has a `token`. Send it on every other request as `Authorization: Token <token>`. Tokens expire after `TOKEN_TTL_HOURS` (12 by default).

## Local setup

You need Python 3.12 or newer. I developed and tested it on 3.13. Local runs use SQLite, so no database server is needed.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt    # or requirements.txt if you don't need tests and lint

cp .env.example .env
# Edit .env and fill in the EVAL_* usernames and passwords.
```

Django does not read `.env` by itself. Export it into the shell before running any `manage.py` command:

```bash
set -a; . ./.env; set +a
```

Quote any value that contains `&`, `;` or spaces in `.env`. A Neon `DATABASE_URL` has `&` in it, and the shell cuts the line there if it isn't quoted.

Then create the tables, seed the demo data and start the server:

```bash
python manage.py migrate
python manage.py seed_demo
python manage.py runserver
```

The API is now on http://127.0.0.1:8000. The UI expects it there by default and runs on http://localhost:5173, which is already in the default `CORS_ALLOWED_ORIGINS`.

### What `seed_demo` does

- Creates the shuttle `SH-01` if it is missing. The 25 locations come from a migration, not from the seed.
- Creates or updates one user per `EVAL_*` pair. A role without both variables is skipped with a warning.
- If the pallet table is empty, writes 7 days of loads and unloads ending at the time you run it. That gives 50 pallets, 86 movements and 14 pallets in stock. The random seed is fixed, so every fresh database gets the same pattern.

It is safe to run again. It never deletes anything, never duplicates history and touches no users other than the three demo ones. Changing an `EVAL_*` password and running it again updates that user's password and signs them out everywhere.

### Resetting local data

```bash
python manage.py reset_demo --yes --sqlite-path ./db.sqlite3
```

This deletes every pallet and movement, sets the shuttle back to idle at 87% battery and seeds the history again. Users are kept. It only runs against SQLite, and `--sqlite-path` has to match `SQLITE_PATH`, so it can't wipe the hosted Postgres database by accident.

### Tests and lint

```bash
pytest          # 215 tests
ruff check .
```

Unset `DATABASE_URL` before running the tests. With it set, pytest tries to create a test database on the hosted Postgres server.

## Environment variables

`.env.example` lists all of them. Nothing is required for a local run except the `EVAL_*` pairs, and those are only needed for demo users and seeded history.

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | unset | Postgres URL. When set, it replaces SQLite. |
| `SQLITE_PATH` | `./db.sqlite3` | SQLite file for local runs. A relative path is resolved against this folder. |
| `DJANGO_SECRET_KEY` | insecure dev key | Must be a real secret when `DJANGO_DEBUG=0`, or the server refuses to start. |
| `DJANGO_DEBUG` | `1` | Set `0` in production. |
| `DJANGO_ALLOWED_HOSTS` | `127.0.0.1,localhost` | Comma-separated hostnames the API answers to. |
| `CORS_ALLOWED_ORIGINS` | `http://localhost:5173` | Comma-separated UI origins allowed to call the API. |
| `WAREHOUSE_TIME_ZONE` | `UTC` | IANA time zone that decides where one dashboard day ends. |
| `TOKEN_TTL_HOURS` | `12` | Login token lifetime. |
| `EVAL_ADMIN_USERNAME`, `EVAL_ADMIN_PASSWORD` | none | Demo admin, created by `seed_demo`. |
| `EVAL_AUDITOR_USERNAME`, `EVAL_AUDITOR_PASSWORD` | none | Demo auditor. |
| `EVAL_TECHNICIAN_USERNAME`, `EVAL_TECHNICIAN_PASSWORD` | none | Demo technician. |

Passwords must be 12 to 128 characters with no spaces. `seed_demo` still sets a password that breaks this rule, with a warning, so the demo login always works.

## Local and hosted differences

| | Local | Hosted |
| --- | --- | --- |
| Database | SQLite file | Postgres on Neon (free tier) |
| Server | `manage.py runserver` | `gunicorn config.wsgi` on Render (free tier) |
| Debug | `DJANGO_DEBUG=1` | `DJANGO_DEBUG=0`, HTTPS only, secure cookies |
| Static files | Django dev server | whitenoise, after `collectstatic` |
| Reset | `reset_demo` | Not available. `reset_demo` refuses to run on Postgres. |

Both databases block double-booking the same cell. Postgres locks the shuttle row for each load or unload. SQLite opens write transactions with `BEGIN IMMEDIATE`, so concurrent writers wait instead of failing with "database is locked". I tested 8 parallel loads into one cell on each engine. One succeeded and seven got `location_occupied`.

## Deploying to Render

The hosted service is a Render web service built from this repo, with Postgres on Neon. Render's own disk is wiped on every deploy and restart, so the data has to live outside it.

Build command:

```bash
pip install -r requirements.txt && python manage.py collectstatic --noinput && python manage.py migrate --noinput && python manage.py seed_demo
```

Start command:

```bash
gunicorn config.wsgi
```

Set `DATABASE_URL`, `DJANGO_SECRET_KEY`, `DJANGO_DEBUG=0`, `DJANGO_ALLOWED_HOSTS=wms-backend-ca0r.onrender.com`, `CORS_ALLOWED_ORIGINS` (the hosted UI URL) and the six `EVAL_*` variables in the service's Environment tab. Also set `PYTHON_VERSION` (for example `3.13.5`), because Render otherwise picks its own default, which may be a version this project hasn't been tested on.

Running `seed_demo` on every build is deliberate. It keeps the demo passwords in sync with the environment and leaves existing pallets alone, so a redeploy doesn't lose data.

## API overview

All responses are JSON. Errors have one shape: `{"detail": "...", "code": "...", "fields": {...}}`.

| Method | Path | Who |
| --- | --- | --- |
| GET | `/health/` | public |
| POST | `/api/auth/login/` | public, 10 per minute per IP |
| POST | `/api/auth/logout/` | any user |
| GET | `/api/auth/me/` | any user |
| GET | `/api/locations/`, `/api/locations/{code}/` | any user |
| POST | `/api/pallets/load/` | technician, admin |
| POST | `/api/locations/{code}/unload/` | technician, admin |
| GET | `/api/pallets/`, `/api/pallets/{id}/` | any user |
| GET | `/api/shuttle/` | any user |
| GET | `/api/movements/` | auditor, admin |
| GET | `/api/dashboard/` | auditor, admin |
| GET, POST | `/api/users/` | admin |
| PATCH | `/api/users/{id}/` | admin |
| POST | `/api/users/{id}/set-password/`, `/deactivate/`, `/reactivate/` | admin |

The root URL `/` has no page and returns 404. That's expected.

## Limitations

### Render free tier

- The service sleeps after 15 minutes without requests. The next request wakes it, and that takes roughly 30 to 60 seconds. The UI's first call after a quiet spell is slow, and an HTTP client with a short timeout may give up. Opening `/health/` first and waiting for it wakes the service.
- Free instances get 750 hours a month per Render workspace. That is enough for one service running all month, but not for several.
- Render can restart free instances at any time, and every restart is another cold start.
- The local disk is wiped on deploy and restart. That's why the data lives on Neon. Nothing should write files to the server.
- There is no shell access on the free tier, so one-off commands like `reset_demo` or `createsuperuser` can't be run on the host. Changes to the hosted data go through the API, Django admin, or a local `manage.py` pointed at the Neon `DATABASE_URL`.
- One small instance (0.1 CPU, 512 MB RAM) serves every request. That's fine for a handful of demo users and not for real load.

### Neon free tier

- Neon suspends the database after a few minutes idle. The first query after that waits for it to start, which adds about a second. On top of a Render cold start, the first request can be slower still.
- Storage and monthly compute hours are capped. The demo data is a few hundred rows, far below the cap.

### The app itself

- Shuttle operations finish instantly. The shuttle status stays `idle` unless an admin changes it in Django admin, and there is no UI for it. A shuttle in `charging`, `fault` or `offline` blocks loads and unloads with a 409.
- Pallets can't be edited or moved between storage cells, and there's no stock count adjustment. A pallet is loaded once and unloaded once.
- Admin accounts are read-only through the API, your own included. Change them with `seed_demo`, `createsuperuser` or Django admin. This stops an admin locking themselves out.
- The UI polls every 3 seconds instead of using websockets. Changes from another session show up within about 3 seconds.
- Seeded history covers the 7 days before the seed ran. On the hosted demo, days after the last real activity show flat lines, which is correct but looks quiet.
- `reset_demo` only works on SQLite. There's no one-command reset for the hosted database.
- Login is limited to 10 attempts per minute per IP. Several evaluators behind one office IP can hit that limit together.
- Tokens are stored in the browser's localStorage by the UI. That avoids cross-site cookie problems between the two hosted domains but is readable by any script on the page. The UI renders no raw HTML, which limits the risk.
- The dashboard counts history from pallet rows on each request. That's cheap at 24 cells and a few hundred pallets. A real warehouse would need daily snapshots.
