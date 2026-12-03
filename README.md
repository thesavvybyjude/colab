# CoLab

Events and publicity system for CoLab Jos: staff publish events, the public sees and registers for them, staff check people in, and each event gets a ready-to-post graphic.

What it should do is in [`specs/001-events-core/spec.md`](specs/001-events-core/spec.md). How and in what order it's being built is in [`specs/001-events-core/plan.md`](specs/001-events-core/plan.md).

## Status

| Slice | What works | State |
|---|---|---|
| 0 Foundation | Public home page, staff sign-in, admin, health check, Docker, CI | Done |
| 1 Staff publish, public sees | Spaces and events in the admin, public upcoming list and event pages, no overlapping approved events in a space (enforced in the database) | Done |
| 2 Pitch and approve | Hosts sign in, pitch events and see only their own; clash check at submission; admins approve, reject or ask for changes (reason required) on a review screen; approvals recorded with who and when; a second proposal for an approved slot can't be approved | Done |
| 3 Registration | Public sign-up with name and phone (email optional), no account; confirmation with a reference; "Full" when capacity is reached, enforced by the database even for simultaneous sign-ups (tested on PostgreSQL); one registration per phone per event, local and +234 formats treated as one number; open-attendance events show no form | Done |
| 4 Check-in | | Next |
| 5 Publicity | | |

## Run it locally

Without Docker (uses SQLite):

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env            # then set DJANGO_SECRET_KEY
export $(grep -v '^#' .env | xargs)
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

With Docker (uses PostgreSQL, capped at 512 MB per container):

```bash
cp .env.example .env            # then set DJANGO_SECRET_KEY
docker compose up --build
docker compose exec web python manage.py createsuperuser
```

Stop it with `docker compose down`. It doesn't start by itself at boot.

Open http://localhost:8000. Staff and hosts sign in at `/login/`. Admins land on `/review/`, hosts on `/proposals/`; the full admin is at `/admin/`.

## Checks

```bash
ruff check . && ruff format --check .
pytest
```

CI runs the same checks against PostgreSQL on every push, then builds the Docker image.

## Stack

Python 3.12, Django 5.2, PostgreSQL 16, server-rendered templates, Gunicorn, WhiteNoise, Docker, GitHub Actions.
