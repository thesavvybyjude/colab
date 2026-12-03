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
| 4 Check-in | Covered by Hub OS module 003 below (QR, offline scanner, walk-ins, attendance) | Done |
| 5 Publicity | Covered by Hub OS module 010 below | Done |

### Hub OS (spec: `specs/002-hub-os/spec.md`)

All 13 modules are built, each with its own test file. 128 tests pass on SQLite and PostgreSQL.

| Layer | Module | What works | Tests |
|---|---|---|---|
| 1 | 001 Identity + accounts | Several roles per person, role changes need a second admin, invite staff, profile, download my data, delete my account | `test_hub_core.py` |
| 1 | 012 Admin + audit | Approvals inbox (requester can't approve, enforced in the database), append-only audit log, hub settings, ops "Today" | `test_hub_core.py` |
| 1 | 002 Membership | Plans, join and pay, renew, pause, desk days, expiry reminders, member-only tickets | `test_membership.py` |
| 1 | 005 Access + occupancy | Visitor passes with Wi-Fi code, live headcount against the safe limit, fix missed check-outs | `test_hub_ops.py` |
| 2 | 006 Reception + inquiries | Public "Ask the team", inbox with owner and follow-up date, notes, turn into a member | `test_hub_ops.py` |
| 2 | 007 Facilities + calendar | Week calendar, room bookings that can't overlap (database rule), closed days | `test_hub_ops.py` |
| 2 | 011 Network ops | Health, devices, unknown-device alerts and blocking, Wi-Fi by role; token-protected router ingest; no browsing data | `test_hub_ops.py` |
| 3 | 003 Events + ticketing | Ticket types, seat holds, QR tickets, offline scanner, walk-ins, transfer or cancel, host attendees and payout | `test_ticketing_payments.py` |
| 3 | 004 Payments | Paystack checkout, signed webhooks processed once, append-only ledger, refunds with second approval, reconciliation, cash and POS | `test_ticketing_payments.py` |
| 3 | 008 Courses | Cohorts, sessions that book rooms, instalments, attendance, materials, completion rule, certificates | `test_courses.py` |
| 3 | 009 Communications | Receipts and confirmations, approved bulk email, audiences, signed unsubscribe, notification settings | `test_comms.py` |
| 4 | 010 Publishing | Graphics from the event record, captions, approval, post schedule, posted records (posting stays manual) | `test_publishing.py` |
| 4 | 013 Reports + AI | Role-scoped summary, CSV reports, plain-word questions (Claude when `ANTHROPIC_API_KEY` is set) | `test_reports.py` |

### Try it with demo data

```bash
export DJANGO_DEBUG=true
python manage.py migrate && python manage.py seed_demo && python manage.py runserver
```

Sign in as `halima` (ops), `ada` (events), `blessing` (reception), `jude` (courses), `kemi` (media), `samuel` (finance),
`peter` (IT), `lily` (host) or `amaka` (member); password `colab-demo-2026`. With no `PAYSTACK_SECRET_KEY`, checkout uses a
labelled test page and no money moves.

### Settings for production

| Variable | For |
|---|---|
| `PAYSTACK_SECRET_KEY` | Real payments; webhook URL is `/pay/webhook/paystack/` |
| `EMAIL_HOST`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `DEFAULT_FROM_EMAIL`, `SITE_URL` | Sending email |
| `NETWORK_INGEST_TOKEN` | The router agent that posts device counts to `/network/ingest/` |
| `ANTHROPIC_API_KEY` (optional) | The reports assistant writes answers with Claude |

Scheduled jobs: `reconcile_payments` (nightly 02:00), `membership_reminders` (daily), `expire_wifi` (every 5 minutes).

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
