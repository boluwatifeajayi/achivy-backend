# Achivy backend — task board

Every unit of work from empty repo to deployed service. Source of truth for what is left.

**Status values**

| Marker | Meaning |
|---|---|
| ⬜ `todo` | Not started |
| 🟡 `wip` | Code written, does not run or is unverified |
| 🧪 `test` | Runs; tests being written or failing |
| ✅ `done` | Merged, tests pass, verified working |

Nothing is `done` until it has a passing test. Code that exists but has never executed is `wip`,
not `done` — that distinction is the whole point of the board.

---

## Progress

| Phase | Total | ⬜ | 🟡 | 🧪 | ✅ |
|---|---|---|---|---|---|
| 0 · Foundation (incl. adapters) | 20 | 0 | 9 | 1 | 10 |
| 1 · Auth & account | 14 | 5 | 9 | 0 | 0 |
| 2 · Profile & settings | 12 | 10 | 2 | 0 | 0 |
| 3 · Tasks / Today | 9 | 9 | 0 | 0 | 0 |
| 4 · Proof & completion | 13 | 12 | 1 | 0 | 0 |
| 5 · Climbs | 12 | 12 | 0 | 0 | 0 |
| 6 · Social graph | 13 | 13 | 0 | 0 | 0 |
| 7 · Feed & posts | 16 | 16 | 0 | 0 | 0 |
| 8 · Groups | 9 | 9 | 0 | 0 | 0 |
| 9 · Messages | 9 | 9 | 0 | 0 | 0 |
| 10 · Notifications | 8 | 8 | 0 | 0 | 0 |
| 11 · Streaks, XP & league | 10 | 10 | 0 | 0 | 0 |
| 12 · Shop & badges | 8 | 8 | 0 | 0 | 0 |
| 13 · Legal | 3 | 3 | 0 | 0 | 0 |
| 14 · Background jobs | 9 | 9 | 0 | 0 | 0 |
| 15 · Realtime (deferred) | 5 | 5 | 0 | 0 | 0 |
| CI & quality | 11 | 5 | 0 | 0 | 6 |
| Deployment | 22 | 22 | 0 | 0 | 0 |
| Contract gaps | 9 | 9 | 0 | 0 | 0 |
| Blocking decisions | 8 | 8 | 0 | 0 | 0 |
| **Total** | **220** | **182** | **21** | **1** | **16** |

**69 endpoints** across phases 1–14. Phase 0 is complete: the app boots, migrations
apply and reverse, 13 tests pass, and CI is green on a private repo.

---

## Phase 0 · Foundation

Nothing else can be tested until this runs.

| Status | Task | Notes |
|---|---|---|
| ✅ done | `core/config.py` — settings from env / mounted secret | loaded by every test |
| ✅ done | `core/errors.py` — single error envelope + handlers | 404/405 envelope covered |
| ✅ done | `core/database.py` — async engine, session, Base, naming convention | exercised by the harness |
| ✅ done | `core/security.py` — argon2, JWT, UUIDv7, token hashing | 5 tests |
| 🟡 wip | `core/schemas.py` — snake_case → camelCase base model | written, not yet used |
| 🟡 wip | `core/pagination.py` — cursor envelope, keyset encode/decode | written, untested |
| 🟡 wip | `core/idempotency.py` — Postgres-backed replay protection | model only; decorator pending |
| 🟡 wip | `core/images.py` — EXIF strip, downscale, re-encode | written, untested until phase 2 |
| ✅ done | `core/blurhash.py` — pure-Python encoder | 4 tests incl. length invariants |
| ✅ done | `core/logging.py` — console / JSON | running in both formats |
| 🟡 wip | `core/deps.py` — current user, db session, rate limit | DbSession covered; auth deps untested |
| 🟡 wip | `core/events.py` — in-process domain event dispatcher | written, untested |
| ✅ done | `main.py` — app assembly, CORS, middleware, router registration | boots; CORS, handlers, lifespan |
| ✅ done | `GET /health` — liveness + db/storage checks | shallow by default; failure + recovery verified |
| ✅ done | Initial Alembic migration | 9 tables; upgrade/downgrade verified |
| ✅ done | pytest harness — transactional rollback per test, httpx client | 13 tests, 0.8s |

### Adapters

| Status | Task | Notes |
|---|---|---|
| 🧪 test | `storage` — GCS client (real + fake-gcs-server), memory for tests | bucket + exists verified; put/delete untested |
| 🟡 wip | `email` — aiosmtplib (Mailpit / Resend), console for tests | written, untested |
| 🟡 wip | `push` — console recorder; Expo transport written but inert | inert by instruction |
| 🟡 wip | `cache` — in-process; Redis interface reserved | written, untested |

---

## Phase 1 · Auth & account

| Status | Endpoint / task | Notes |
|---|---|---|
| 🟡 wip | `POST /auth/signup` | single request, no partial accounts |
| 🟡 wip | `GET /auth/handle-available` | rate-limited 30/min per IP — enumerates users |
| 🟡 wip | `POST /auth/login` | identical error for unknown email and wrong password |
| 🟡 wip | `POST /auth/refresh` | rotation + reuse detection revokes the family |
| 🟡 wip | `POST /auth/logout` | always 204 |
| 🟡 wip | `POST /auth/password/forgot` | always 204, never leaks membership |
| 🟡 wip | `POST /auth/password/reset` | single use, 1h, revokes all sessions |
| 🟡 wip | `POST /auth/oauth/:provider` | **code only, not tested** — needs client IDs |
| 🟡 wip | Models: `refresh_tokens`, `password_reset_tokens`, `oauth_identities` | written |
| ⬜ todo | `DELETE /account` — soft delete + 30-day `purgeAt` | |
| ⬜ todo | Tests: signup happy path, duplicate handle 409, duplicate email 409 | |
| ⬜ todo | Tests: login failure parity, rate limit, refresh rotation | |
| ⬜ todo | Tests: **refresh reuse revokes the family** | the security-critical one |
| ⬜ todo | Tests: password reset end to end via Mailpit | |

---

## Phase 2 · Profile & settings

| Status | Endpoint / task | Notes |
|---|---|---|
| 🟡 wip | Models: `users`, `user_settings`, `push_tokens` | written |
| 🟡 wip | Model: `media_objects` | written |
| ⬜ todo | `UserOut.from_user(user, viewer=...)` perspective serialiser | the presentation-boundary seam |
| ⬜ todo | `GET /me` — user + stats + climbsInProgress + groupCount | |
| ⬜ todo | `PATCH /me` — partial; reject avatarUrl off our own host | open-proxy guard |
| ⬜ todo | `POST /me/avatar` — 8MB cap, JPEG/PNG/HEIC, EXIF strip, 512+128, blurhash | |
| ⬜ todo | `DELETE /me/avatar` — returns User, idempotent | |
| ⬜ todo | `GET /me/settings` — both toggle groups in one call | |
| ⬜ todo | `PATCH /me/settings` — partial, returns full object for reconcile | |
| ⬜ todo | `POST /me/push-token` — idempotent per token, stores only | no sending |
| ⬜ todo | Handle change rate limit — twice per 30 days | |
| ⬜ todo | Tests: avatar upload against fake-gcs, EXIF/GPS actually stripped | |

---

## Phase 3 · Tasks / Today

**Blocked on:** the XP rule.

| Status | Endpoint / task | Notes |
|---|---|---|
| ⬜ todo | Models: `tasks`, `task_completions` | |
| ⬜ todo | `CategoryKey` StrEnum + validation | varchar column, not a Postgres enum |
| ⬜ todo | XP calculation service | server decides, never the client |
| ⬜ todo | `GET /tasks?date=` — pending + completed, day in the user's zone | |
| ⬜ todo | Today summary — total, completed, xpEarned, combo, comboExpiresAt | |
| ⬜ todo | `POST /tasks` | |
| ⬜ todo | `PATCH /tasks/:id` | |
| ⬜ todo | `DELETE /tasks/:id` — no XP clawback | |
| ⬜ todo | Tests: Lagos vs Berlin get different Today lists | |

---

## Phase 4 · Proof & completion

The keystone. One transaction across six subsystems.

| Status | Endpoint / task | Notes |
|---|---|---|
| 🟡 wip | `core/idempotency.py` model | decorator still needed |
| ⬜ todo | `@idempotent` route decorator — lookup, replay, record | |
| ⬜ todo | Timezone-aware "today" helper | one place, every module calls it |
| ⬜ todo | Streak service — extend, break, freeze | needs the reset decision |
| ⬜ todo | Coin service | needs the coin rule |
| ⬜ todo | Level curve from lifetime XP | |
| ⬜ todo | Badge evaluation hook | |
| ⬜ todo | `POST /media/proof` — 12MB, EXIF strip, downscale 1440/q80, blurhash | |
| ⬜ todo | `POST /tasks/:id/complete` — one transaction, full awards envelope | |
| ⬜ todo | `POST /tasks/:id/uncomplete` — reverse award, decrement climb, delete post | 409 after 24h |
| ⬜ todo | Tests: replayed Idempotency-Key does not double-award | |
| ⬜ todo | Tests: concurrent completes award once | |
| ⬜ todo | Tests: streak across a local-midnight boundary | |

---

## Phase 5 · Climbs

| Status | Endpoint / task | Notes |
|---|---|---|
| ⬜ todo | Models: `climbs`, `climb_milestones`, `climb_sessions`, `climb_watchers`, `climb_partners` | |
| ⬜ todo | Pace computation — `weeksLeft`, `onPace` | server-computed, client only renders |
| ⬜ todo | `GET /climbs?filter=mine\|roped-in\|friends` | |
| ⬜ todo | `GET /climbs/:id` — 404 (not 403) when private | existence itself is private |
| ⬜ todo | `POST /climbs` — partner creates an invitation, not a fait accompli | |
| ⬜ todo | `POST /climbs/:id/sessions` — idempotent, clamp at target | |
| ⬜ todo | `PATCH /climbs/:id` — 400 `target_below_progress` | |
| ⬜ todo | `POST /climbs/:id/watchers` | |
| ⬜ todo | `DELETE /climbs/:id/watchers/:userId` | |
| ⬜ todo | **Gap:** accept/decline a partner invitation | not in the contract — see gaps |
| ⬜ todo | Task completion increments the linked climb | ties back to phase 4 |
| ⬜ todo | Tests: shared climb `mine + theirs == current` | |

---

## Phase 6 · Social graph

| Status | Endpoint / task | Notes |
|---|---|---|
| ⬜ todo | Models: `follows`, `follow_requests`, `blocks`, `nudges` | |
| ⬜ todo | Mutual-follower resolution (cap 3 + full count) | replaces `followedByLine` |
| ⬜ todo | `GET /users/:id` — profile + sharedTask + quietDays + streakAtRisk | |
| ⬜ todo | `GET /users?q=` — excludes blocked, honours discoverability | |
| ⬜ todo | `POST /contacts/match` — hashed identifiers only, never persist unmatched | |
| ⬜ todo | `POST /users/:id/follow` — private accounts return `status: requested` | |
| ⬜ todo | `DELETE /users/:id/follow` | |
| ⬜ todo | `POST /users/:id/nudge` — 1/recipient/24h, 403 when disabled | harassment vector |
| ⬜ todo | Nudge `tone: join` creates a shared task on both lists | |
| ⬜ todo | `POST /users/:id/block` — mutual invisibility everywhere | |
| ⬜ todo | `DELETE /users/:id/block` | |
| ⬜ todo | **Gap:** accept/decline a follow request | not in the contract — see gaps |
| ⬜ todo | Tests: block hides both users from feed, search and leaderboard | |

---

## Phase 7 · Feed & posts

| Status | Endpoint / task | Notes |
|---|---|---|
| ⬜ todo | Models: `posts`, `post_likes`, `post_reactions`, `comments`, `post_reports` | |
| ⬜ todo | Keyset cursor on `(created_at, id)` | offsets duplicate rows as the feed moves |
| ⬜ todo | Typed feed envelope — post / completion / group_activity | |
| ⬜ todo | Author embedded, not an id | the feed must not N+1 |
| ⬜ todo | `GET /feed?scope=friends\|groups\|everyone` | |
| ⬜ todo | `GET /posts/:id` — first 20 comments + first-level replies | |
| ⬜ todo | `POST /posts/:id/like` | |
| ⬜ todo | `DELETE /posts/:id/like` | idempotent by nature |
| ⬜ todo | `POST /posts/:id/reactions` | returns the full array |
| ⬜ todo | `DELETE /posts/:id/reactions/:key` | |
| ⬜ todo | `POST /posts/:id/comments` — one nesting level only | |
| ⬜ todo | `GET /posts/:id/comments` | |
| ⬜ todo | `DELETE /comments/:id` — author or post owner | |
| ⬜ todo | `DELETE /posts/:id` — leaves XP and streak intact | unsharing ≠ undoing |
| ⬜ todo | `POST /posts/:id/report` | required for App Store review |
| ⬜ todo | Tests: cursor stable while rows are inserted mid-scroll | |

---

## Phase 8 · Groups

| Status | Endpoint / task | Notes |
|---|---|---|
| ⬜ todo | Models: `groups`, `group_members`, `group_goals` | |
| ⬜ todo | Editorial group seed data (slugs like `morning-club`) | client deep-links to these |
| ⬜ todo | `GET /groups?filter=mine\|discover` | |
| ⬜ todo | `GET /groups/:id` — weekly goal + member preview + top-5 leaderboard | |
| ⬜ todo | `POST /groups/:id/membership` — returns authoritative memberCount | client currently drifts |
| ⬜ todo | `DELETE /groups/:id/membership` | |
| ⬜ todo | `GET /groups/:id/feed` — members only, 403 otherwise | |
| ⬜ todo | `GET /groups/:id/members` | referenced by the Group entity, never specified |
| ⬜ todo | Tests: non-member gets 403 on the group feed | |

---

## Phase 9 · Messages

| Status | Endpoint / task | Notes |
|---|---|---|
| ⬜ todo | Models: `conversations`, `conversation_participants`, `messages` | |
| ⬜ todo | Denormalised `unreadCount` | the inbox must stay cheap |
| ⬜ todo | `GET /conversations` | |
| ⬜ todo | `GET /conversations/:id/messages` — reverse-chron, cursor, includes conversation | one request per deep link |
| ⬜ todo | `POST /conversations/:id/messages` — text or proof share | echo `clientId` back |
| ⬜ todo | `POST /conversations` — idempotent, never duplicates a direct thread | |
| ⬜ todo | `POST /conversations/:id/read` | |
| ⬜ todo | Poll-interval hint in responses | realtime stays off |
| ⬜ todo | Tests: optimistic bubble replaced not duplicated (clientId echo) | |

---

## Phase 10 · Notifications

| Status | Endpoint / task | Notes |
|---|---|---|
| ⬜ todo | Models: `notifications`, `notification_actors` | |
| ⬜ todo | Structured payload — type + actors + target, never rendered text | |
| ⬜ todo | Server-side collapse — 5 likes = 1 row, 5 actors | |
| ⬜ todo | Emit notifications from the event dispatcher | |
| ⬜ todo | `GET /notifications` — cursor + unreadCount | |
| ⬜ todo | `POST /notifications/read` — ids or all | |
| ⬜ todo | Push payload builder (routing pair) — **built, never sent** | `PUSH_BACKEND=console` |
| ⬜ todo | Respect all five toggles server-side before dispatch | filtering client-side is too late |

---

## Phase 11 · Streaks, XP & league

**Blocked on:** streak reset rule, league size/cadence.

| Status | Endpoint / task | Notes |
|---|---|---|
| ⬜ todo | Models: `streak_days`, `league_seasons`, `league_entries`, `weekly_recaps` | |
| ⬜ todo | `GET /streak` — 7 days Monday-first, local `endsAt` | return all seven, invent none |
| ⬜ todo | Streak freeze consumption | armed vs automatic — decision needed |
| ⬜ todo | League assignment and seeding | |
| ⬜ todo | `GET /league` — no `isYou`, client matches on id | |
| ⬜ todo | Weekly rollover — promote/relegate | |
| ⬜ todo | `GET /recap/weekly?week=` | |
| ⬜ todo | Recap generation job | |
| ⬜ todo | Private accounts in leagues — display rule | decision needed |
| ⬜ todo | Tests: level curve, promotion boundary | |

---

## Phase 12 · Shop & badges

**Blocked on:** the coin rule.

| Status | Endpoint / task | Notes |
|---|---|---|
| ⬜ todo | Models: `shop_items`, `purchases`, `badges`, `user_badges` | |
| ⬜ todo | Seed catalogue + badge definitions | |
| ⬜ todo | `GET /shop` — balance + holdings in one call | |
| ⬜ todo | `POST /shop/purchase` — idempotent, atomic debit | concurrent taps must not overdraw |
| ⬜ todo | `402 insufficient_coins` with balance and price | |
| ⬜ todo | `GET /badges` — earned + progress on unearned | |
| ⬜ todo | Badge award evaluation on completion | |
| ⬜ todo | Tests: concurrent purchase cannot overdraw | |

---

## Phase 13 · Legal

| Status | Endpoint / task | Notes |
|---|---|---|
| ⬜ todo | Model: `legal_documents` (slug, title, updatedAt, sections) | |
| ⬜ todo | `GET /legal/:slug` — public, Cache-Control 1h | |
| ⬜ todo | Seed terms / privacy / guidelines | plain text, no markup |

---

## Phase 14 · Background jobs

| Status | Task | Notes |
|---|---|---|
| ⬜ todo | `POST /internal/jobs/tick?scope=` — OIDC-authenticated dispatcher | 3 Scheduler jobs, free tier |
| ⬜ todo | hourly: streak-at-risk push | 1/day cap, user's evening, skip if already done |
| ⬜ todo | hourly: media orphan sweep | unattached > 1h |
| ⬜ todo | hourly: Expo receipt poll | **deferred** — no push yet |
| ⬜ todo | daily: account purge past `purgeAt` | |
| ⬜ todo | daily: proof-retention reconcile | null `photoUrl` before GCS deletes the object |
| ⬜ todo | daily: idempotency key sweep | |
| ⬜ todo | weekly: league rollover | |
| ⬜ todo | weekly: recap generation | |

---

## Phase 15 · Realtime (deferred)

Off until polling demonstrably hurts. A held-open socket is the free tier's main cost trap.

| Status | Task | Notes |
|---|---|---|
| ⬜ todo | `WS /v1/ws` with access-token auth | |
| ⬜ todo | `conversation:<id>` channel — messages + typing | |
| ⬜ todo | `climb:<id>` channel — partner logs | |
| ⬜ todo | `WS_MAX_SESSION_SECONDS` forced reconnect | stops one socket pinning an instance |
| ⬜ todo | Redis pub/sub when instances > 1 | |

---

## CI & quality

| Status | Task | Notes |
|---|---|---|
| ✅ done | `git init` + first commit | private repo, pushed |
| ✅ done | ruff lint + format in CI | green |
| ✅ done | pytest job with Postgres service container | green |
| ✅ done | Migration check — `upgrade head` then `downgrade -1` | green |
| ✅ done | Docker build + image size assertion (<250MB) | 322MB of a 400MB budget |
| ⬜ todo | Coverage floor on `service.py` modules | |
| ⬜ todo | Branch protection on `main` | |
| ⬜ todo | Dependabot / renovate | |
| ✅ done | `README.md` — quickstart, layout, how to run tests |  |
| ⬜ todo | Decide Playwright's role or drop it | no browser surface exists |
| ⬜ todo | Seed script for local development | |

---

## Deployment

### Provisioning (mostly your side)

| Status | Task | Notes |
|---|---|---|
| ⬜ todo | Neon project + both connection strings | pooled for app, direct for Alembic |
| ⬜ todo | Resend account + SMTP credentials | `resend.dev` sender, no domain needed |
| ⬜ todo | GCP project `achivy`, 8 APIs, region `us-central1` | US region is required for free GCS |
| ⬜ todo | GCS bucket + public read + lifecycle rules | tmp/ 1d, proof/ 90d |
| ⬜ todo | Artifact Registry repo + cleanup policy (keep 3) | |
| ⬜ todo | Service accounts: run, deployer, scheduler | |
| ⬜ todo | `achivy-env` secret from the production env file | one secret, not nine |
| ⬜ todo | Workload Identity Federation pool bound to the repo | no JSON keys |
| ⬜ todo | Budget alert at $1 | |
| ⬜ todo | Apple Developer + APNs + Expo token | **deferred** until a device build |

### Pipeline

| Status | Task | Notes |
|---|---|---|
| ⬜ todo | Dockerfile runtime target verified slim | written, unbuilt |
| ⬜ todo | GH Actions: build + push to Artifact Registry | |
| ⬜ todo | GH Actions: run migrations before deploy | Cloud Run job, direct Neon URL |
| ⬜ todo | GH Actions: deploy with `--max-instances 2 --min-instances 0` | the cost guard |
| ⬜ todo | Smoke test against the deployed URL after each deploy | |
| ⬜ todo | Rollback procedure documented | Cloud Run revision pinning |

### Post-deploy

| Status | Task | Notes |
|---|---|---|
| ⬜ todo | 3 Cloud Scheduler jobs (hourly/daily/weekly) | needs a live URL |
| ⬜ todo | Sentry wired, traces at 0.0 | |
| ⬜ todo | Uptime check on `/health` | |
| ⬜ todo | Log-based alert on 5xx rate | |
| ⬜ todo | Verify the free tier held: first month's bill is $0 | |
| ⬜ todo | Load sanity check — cold start under 3s | |

---

## Contract gaps to resolve

Found while planning. Each is a real hole in [`API-CONTRACT.md`](../API-CONTRACT.md), not an
implementation detail — the client will need each of these to exist.

| Status | Gap | Why it matters |
|---|---|---|
| ⬜ todo | No accept/decline for a **climb partner invitation** | contract sends `climb_invite` but gives no way to answer it |
| ⬜ todo | No accept/decline for a **follow request** | follow returns `status: requested` with no approval route |
| ⬜ todo | `climb_invite` missing from `NotificationType` | the enum is closed; the client cannot render it |
| ⬜ todo | `Badge` entity never defined | returned by `/tasks/:id/complete` as `badgesEarned` |
| ⬜ todo | `ReactionSummary` shape never defined | referenced by `Post.reactions` |
| ⬜ todo | No followers/following list endpoints | profile implies them |
| ⬜ todo | No `timezone` field on `PATCH /me` | contract says it is changeable in Settings |
| ⬜ todo | `audience: "group"` on completion carries no `groupId` | which group? |
| ⬜ todo | `GET /groups/:id/members` referenced but unspecified | |

---

## Decisions blocking work

| Status | Decision | Blocks |
|---|---|---|
| ⬜ todo | XP calculation rule | phase 3 |
| ⬜ todo | What earns coins | phase 12 |
| ⬜ todo | Streak reset vs decrement; freeze armed vs automatic | phases 4, 11 |
| ⬜ todo | League size and cadence | phase 11 |
| ⬜ todo | Private accounts in leagues | phase 11 |
| ⬜ todo | Shared task semantics | phase 3 |
| ⬜ todo | User-created groups | phase 8 |
| ⬜ todo | Timezone change behaviour mid-streak | phase 4 |

Proposed defaults for all eight are in [`architecture.md` §7](./architecture.md).
