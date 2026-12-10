# Achivy API

Backend for the Achivy mobile app. FastAPI modular monolith on PostgreSQL, running on Cloud Run.

**Live:** https://achivy-api-649643871852.us-central1.run.app · `GET /health`

Push to `main` deploys it. Tests run first, and a failed health check rolls the
release back.

- [`docs/operations.md`](docs/operations.md) — **what is running, how to change it, what to do when it breaks**
- [`API-CONTRACT.md`](API-CONTRACT.md) — the contract this implements, endpoint by endpoint
- [`TASKS.md`](TASKS.md) — the board: every task, with status
- [`docs/architecture.md`](docs/architecture.md) — module layout, adapter boundaries, build order
- [`docs/access-and-secrets.md`](docs/access-and-secrets.md) — accounts, IAM, and how this stays free
- [`docs/secrets-checklist.md`](docs/secrets-checklist.md) — every credential and where it came from

---

## Quickstart

Requires Docker. Nothing else — no local Python, no cloud account.

```bash
cp .env.example .env.dev # create your local development configuration
make up      # start postgres, mailpit, fake-gcs and the api
make migrate # apply migrations
make smoke   # curl /health
```

| | |
|---|---|
| API | http://localhost:8080 |
| Interactive docs | http://localhost:8080/docs |
| Mail inbox | http://localhost:8025 |
| Database browser | http://localhost:8081 — `make db` |

`make help` lists everything else.

## Local stack

Every cloud dependency has a container standing in for it. Two of the three are not adapters at
all — they are the same client library pointed somewhere else, so the code path you run locally is
the code path that runs in production.

| Container | Production | What changes |
|---|---|---|
| `postgres:16-alpine` | Neon | connection string |
| `fsouza/fake-gcs-server` | Cloud Storage | `GCS_API_ENDPOINT` — *same `google-cloud-storage` client* |
| `axllent/mailpit` | Resend | SMTP host and credentials — *same `aiosmtplib` client* |
| — | Expo push | **the implementation**; no emulator exists |

Push is inert in development: `PUSH_BACKEND=console` records payloads and sends nothing.

## Layout

```
app/
  main.py         app assembly; every router is registered here and nowhere else
  core/           config, errors, database, security, pagination, images, events
  adapters/       storage · email · push · cache — the outside world, behind interfaces
  modules/        one per product area: auth, users, tasks, climbs, feed, ...
migrations/       alembic
tests/
```

Each module is the same four files:

| File | Holds |
|---|---|
| `models.py` | SQLAlchemy tables |
| `schemas.py` | Pydantic request/response shapes |
| `service.py` | business logic and transactions |
| `router.py` | endpoints, status codes, auth |

Dependencies flow one way: `router → service → models`. `core/` and `adapters/` are importable
anywhere; neither imports a module.

## Conventions

- **snake_case in Python, camelCase on the wire.** The base schema handles it; never hand-write
  a camelCase field name.
- **No presentation in responses.** No `timeAgo`, no `isYou`, no rendered prose. See
  the presentation boundary in the contract.
- **All times UTC ISO-8601**, field names ending in `At`. Streak days are computed in the user's
  own IANA zone.
- **XP, coins and streaks are server-authoritative** and mutate inside one transaction.

## Testing

```bash
make test
```

Tests run against a real Postgres in a transaction that is rolled back, so they share one database
and stay independent. Storage uses the in-memory adapter; email uses a console recorder.

Not tested yet, deliberately: push delivery and Apple/Google sign-in. Both are coded and both need
credentials that arrive with the mobile build.

## Configuration

| File | Purpose |
|---|---|
| `.env.example` | documented template of every variable |
| `.env.dev` | local development config, gitignored |
| `.env` | your local overrides, gitignored |
| `/secrets/env` | in production: one mounted Secret Manager secret |

Later files win, so a value in `.env` overrides `.env.dev`.

## License

Licensed under the [MIT License](LICENSE).
