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

## What this API does

Achivy is a social habit tracker: a to-do list your friends can see. You complete tasks, prove them with a photo, and earn XP, coins and streaks. This service is the source of truth for all of it, mounted under `/v1`.

| Module | Responsibility |
|---|---|
| `auth` | Email/password signup and login, Sign in with Apple and Google, rotating refresh tokens, password reset by emailed code |
| `users` | Profile, avatar upload, settings (privacy, notification toggles), push token registration, account deletion with a 30-day recovery window |
| `tasks` | Daily tasks, agenda, completion and undo. Completion is one transaction that awards XP, coins, streak, badges and optionally creates a feed post |
| `climbs` | Long-term goals (count / milestones / streak) with server-computed pace, sessions, watchers, partner and group climbs |
| `feed` | Posts, likes, emoji reactions, threaded comments, reports. Scopes: friends, groups, everyone |
| `social` | Follows and follow requests, blocks, nudges (kind / competitive / join), user search, suggestions, contact matching by salted hash |
| `groups` | Seeded and user-created groups, membership, weekly goals, group feeds |
| `messages` | Direct and group conversations, text and proof messages, read state |
| `notifications` | In-app inbox and push via Expo, with per-category toggles enforced server-side |
| `progress` | Streak screen, weekly leagues with promotion and relegation, Sunday recaps |
| `shop` | Coin shop (streak freeze, XP boost, gold frame, confetti), inventory and badges |
| `media` | Image upload pipeline: EXIF strip, downscale, re-encode, blurhash, retention |
| `realtime` | WebSocket at `/v1/ws` for live conversations and shared climbs |
| `legal` | Terms, privacy policy and community guidelines served as data |
| `jobs` | `/internal/jobs/tick`, called by Cloud Scheduler with scope `frequent`, `daily` or `weekly` |

### Game rules

All numbers live in `app/core/gamification.py` and are proposed defaults, not final product decisions.

- **XP**: 15 / 25 / 35 base by category effort, plus 10 when proof is attached.
- **Levels**: cumulative XP for level *n* is `125 · n · (n − 1)`.
- **Combo**: 3+ completions in a local day doubles XP.
- **Coins**: 5 per completion, +50 on every 7th streak day, +100 on league promotion.
- **Streaks**: counted in the user's IANA timezone. A missed day resets to zero unless a freeze was armed.
- **Leagues**: 25 per league, five tiers (Bronze to Diamond) with three divisions each. Top 5 promote, bottom 5 relegate weekly. Private accounts show as "Achiver".
- **Badges**: First Step, Early Bird, Night Owl, Week One.

### Background jobs

| Scope | Cadence | Jobs |
|---|---|---|
| `frequent` | every 30 min | morning nudge, pending-task reminder, streak-at-risk push, orphan media sweep, push receipt polling |
| `daily` | daily | purge deleted accounts, proof retention (60 days), idempotency key sweep |
| `weekly` | weekly | league rollover, recap generation |

Push timing is evaluated in each user's own local time.

### Security and privacy

- Argon2 password hashing, JWT access tokens (15 min) and rotating refresh tokens (60 days).
- Rate limiting and `Idempotency-Key` replay protection on anything that moves XP, coins or streaks.
- Uploaded photos have location data stripped.
- Contact matching compares irreversible salted hashes and never stores non-matches.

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
