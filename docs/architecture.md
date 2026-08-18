# Architecture & build plan

> **Status: proposal, awaiting sign-off.** Nothing below is settled. The foundation code
> currently on disk (`app/`) implements this shape, but it does not run yet and can be changed
> or deleted wholesale.

Companion documents: [`API-CONTRACT.md`](../API-CONTRACT.md) is what we build to;
[`access-and-secrets.md`](./access-and-secrets.md) is where it runs.

---

## 1. The shape: modular monolith

One deployable, one database, hard internal boundaries. Not microservices, and not a flat
`routers/ models/ schemas/` layout either — those split code by *what it is* rather than by
*what it's about*, which means a change to "climbs" touches five directories.

A **module** owns one area of the product. Modules map to the contract's endpoint groups, so a
question like "where does nudging live?" has one answer.

```
app/
  main.py                  app assembly, middleware, router registration
  core/                    things every module needs and no module owns
    config.py              settings (one place env vars are read)
    database.py            engine, session, Base, timestamps
    security.py            password hashing, JWT, token generation
    errors.py              the single error envelope
    schemas.py             base Pydantic model (snake_case -> camelCase)
    pagination.py          cursor envelope + keyset encode/decode
    idempotency.py         replay protection (Postgres-backed)
    deps.py                current_user, db session, rate limiting
    images.py              EXIF strip, downscale, re-encode
    blurhash.py            pure-Python encoder
    logging.py             console locally, JSON on Cloud Run
  adapters/                the outside world, behind interfaces
    storage/  email/  push/  cache/
  modules/
    auth/  users/  tasks/  climbs/  feed/  social/  groups/
    messages/  notifications/  progress/  shop/  media/  legal/  jobs/
```

Every module is the same four files. Boring on purpose:

| File | Holds | Never holds |
|---|---|---|
| `models.py` | SQLAlchemy tables | request/response shapes |
| `schemas.py` | Pydantic in/out shapes | database access |
| `service.py` | business logic, transactions | HTTP concerns (status codes, headers) |
| `router.py` | endpoints, auth, status codes | business logic |

**The dependency rule:** `router → service → models`, and `core`/`adapters` are importable from
anywhere. Nothing flows back up — a service never imports a router, and `core` never imports a
module.

### Cross-module dependencies

Modules genuinely need each other: a post embeds a user, a task increments a climb, a completion
writes a notification. Two rules keep that from becoming a knot:

1. **Models may be imported across modules.** It is one database with real foreign keys;
   pretending otherwise adds ceremony and buys nothing.
2. **Behaviour crosses only through `service.py`.** `feed.service` calls `social.service.is_following(...)`;
   it does not reimplement the follow check with its own query.

When a rule 2 call would be circular (completion → notification → post), the caller emits a
domain event instead. One in-process dispatcher in `core/events.py`, subscribers registered at
startup. This is also the seam where background work moves off the request path later.

---

## 2. Adapters: what actually changes between dev and prod

Four ports. The point is that **three of them are the same code in both environments** — only
configuration moves.

| Port | Dev | Prod | What changes |
|---|---|---|---|
| Database | `postgres:16-alpine` | Neon | connection string |
| `storage` | `fake-gcs-server` | Cloud Storage | `GCS_API_ENDPOINT` env var |
| `email` | Mailpit | Resend | SMTP host, port, credentials |
| `push` | console logger | Expo | **the implementation** — no emulator exists |
| `cache` | in-process dict | in-process dict | nothing, until Cloud Run exceeds one instance |

The storage adapter is worth dwelling on: it uses the real `google-cloud-storage` client against
`fake-gcs-server`, rather than a hand-written local-filesystem implementation. An adapter only
exercised in production is one you learn about in production.

Push is the exception, and per your instruction it stays inert: `PUSH_BACKEND=console` records
payloads and sends nothing. The payload-building logic lives in shared code, so what goes untested
is the transport, not the decision of what to send.

---

## 3. Cross-cutting decisions

These apply everywhere, so they are settled once here rather than argued per endpoint.

**The presentation boundary is enforced, not documented.** Response schemas are the only way data
leaves the app, and they contain no `tone`, `timeAgo`, `isYou`, or rendered prose. Perspective-
dependent fields use one convention — `UserOut.from_user(user, viewer=current_user)` — so
"following", "followsYou" and "absent on self" are decided in one place instead of at every call
site.

**camelCase happens automatically.** A base Pydantic model with `alias_generator=to_camel`; FastAPI
serialises by alias. We write `avatar_url` in Python and the client sees `avatarUrl`. No manual
field naming, no drift.

**Enumerations are varchar plus a Python `StrEnum`, not Postgres enums.** `ALTER TYPE` takes a lock
and every new category becomes a migration; the contract already says these are versioned and
require a client release. Validation at the edge is enough.

**Money-equivalents are server-authoritative and transactional.** XP, coins and streak are written
only by services, never derived client-side, and `POST /tasks/:id/complete` is one database
transaction so the celebration screen renders from one response.

**Idempotency is a decorator, not a per-endpoint chore.** Any route that moves XP, coins or streak
declares it; the `Idempotency-Key` lookup, replay and record all happen in one wrapper.

**Time is stored UTC, reasoned about local.** Every user row carries an IANA zone. "Today" for
streaks is computed against it. This is the single most breakage-prone rule in the contract and it
belongs in one helper that every module calls.

**Soft delete everywhere it matters.** Users get `deleted_at` + `purge_at`; the daily job does the
hard delete after the 30-day window.

---

## 4. Data model at a glance

Roughly 25 tables. Grouped by owning module:

| Module | Tables |
|---|---|
| users | `users`, `user_settings`, `push_tokens` |
| auth | `refresh_tokens`, `password_reset_tokens`, `oauth_identities` |
| tasks | `tasks`, `task_completions` |
| climbs | `climbs`, `climb_milestones`, `climb_sessions`, `climb_watchers`, `climb_partners` |
| feed | `posts`, `post_likes`, `post_reactions`, `comments`, `post_reports` |
| social | `follows`, `follow_requests`, `blocks`, `nudges` |
| groups | `groups`, `group_members`, `group_goals` |
| messages | `conversations`, `conversation_participants`, `messages` |
| notifications | `notifications`, `notification_actors` |
| progress | `streak_days`, `league_seasons`, `league_entries`, `weekly_recaps` |
| shop | `shop_items`, `purchases`, `badges`, `user_badges` |
| media | `media_objects` |
| core | `idempotency_keys` |

Three deserve early attention because they are read on nearly every screen:
`users` (embedded in every feed item), `follows` (the feed's fan-out), and `notifications`
(collapsed server-side — five likes is one row with five actors).

---

## 5. Build order

Vertical slices, not horizontal layers. Each phase ends with endpoints you can call and tests that
pass, rather than "all the models" followed by "all the routers".

| # | Phase | Endpoints | Depends on | Notes |
|---|---|---|---|---|
| 0 | **Foundation** | `/health` | — | *~80% written.* Needs `main.py`, first migration, test harness |
| 1 | **Auth & account** | 9 | 0 | *~90% written.* OAuth coded but untested by your instruction |
| 2 | **Profile & settings** | 7 | 1 | First real storage exercise: avatar upload, EXIF strip, blurhash |
| 3 | **Tasks / Today** | 5 | 1 | Needs the XP rule (§7) |
| 4 | **Proof & completion** | 2 | 2, 3 | **The keystone.** One transaction across XP, coins, streak, climb, post, badges |
| 5 | **Climbs** | 6 | 4 | Partner invites, milestones, watchers |
| 6 | **Social graph** | 7 | 2 | follow / block / search / nudge / contact match |
| 7 | **Feed & posts** | 9 | 4, 6 | Heterogeneous typed envelope, keyset cursor |
| 8 | **Groups** | 5 | 6, 7 | |
| 9 | **Messages** | 5 | 6 | Polling, not sockets |
| 10 | **Notifications** | 2 | 6, 7 | Structured only; collapse repeats server-side |
| 11 | **Streaks, XP, league** | 3 | 4 | Needs league + streak decisions (§7) |
| 12 | **Shop & badges** | 3 | 4 | Needs the coin rule (§7) |
| 13 | **Legal** | 1 | 0 | Trivial |
| 14 | **Jobs** | 1 | most | The hourly/daily/weekly tick dispatcher |
| 15 | **Realtime** | — | 9 | Deferred: WebSockets are the free tier's main cost trap |

Phase 4 is the one to get right. It is the only place several subsystems mutate together, it is
where idempotency actually matters, and every later phase reads what it writes.

---

## 6. Testing

| Layer | Tool | Runs |
|---|---|---|
| Unit (blurhash, XP maths, streak/timezone) | pytest, no I/O | every commit, milliseconds |
| Integration (endpoints, real Postgres) | pytest + httpx + compose | every commit |
| Migrations (up, then down) | alembic in CI | every commit |

Each test runs in a transaction that rolls back, so tests share one database and stay independent.
Storage is the in-memory adapter in unit tests and `fake-gcs-server` in integration tests, so the
GCS code path is genuinely covered.

**Not tested, by your instruction:** push delivery, Apple/Google sign-in. Both are coded; both need
credentials that arrive with the mobile build.

**Open question on Playwright.** You listed it in the stack, but this repo has no browser surface —
it is a JSON API. For API end-to-end coverage, `httpx` against a running container is faster and
simpler. Playwright would earn its place if you plan a web dashboard, an admin panel, or a web
client later. Worth telling me which, so I either wire it up for a future surface or leave it out.

---

## 7. Product decisions that block specific phases

From §Open decisions in the contract. Each has a proposed default so nothing stalls — say the word
and I use these, or override any of them.

| Decision | Blocks | Proposed default |
|---|---|---|
| How is XP calculated? | 3 | Base by category (15/25/35), +10 if proof required, × active combo |
| What earns coins? | 12 | 5 per completion, 50 per 7-day streak milestone, 100 per league promotion |
| Missed day: reset or decrement? | 11 | Hard reset to 0; a freeze must be **armed** in advance, not auto-consumed |
| League size and cadence | 11 | 25 players, weekly, top 5 promote / bottom 5 relegate |
| Private accounts in leagues? | 11 | Yes, but shown as "Achiver" with no avatar — a leaderboard needs a full field |
| Shared task semantics | 3 | One row per person; completing yours does not complete theirs |
| Group creation by users? | 8 | Not at launch — editorial groups only, no roles model needed yet |
| Timezone changes | 4 | Pin at signup, changeable in Settings, never inferred from the device |

The first three block real work. The rest can be decided when their phase arrives.

---

## 8. What exists right now

Written and consistent with this plan, but **not running** — no `main.py`, no migration, no tests:

- `core/`: config, errors, database, security, schemas, pagination, idempotency, images, blurhash, logging, deps
- `adapters/`: all four ports, dev and prod implementations
- `modules/auth/`: models, schemas, service, router, oauth
- `modules/users/models.py`, `modules/media/models.py`
- `Dockerfile` (dev + slim runtime targets), `docker-compose.yml`, `alembic.ini`, `pyproject.toml`

Missing to reach a first `docker compose up`: `main.py`, the users module's schemas/service/router,
the health endpoint, the initial Alembic migration, and the pytest harness. Roughly a phase-0
finish plus phase 2.
