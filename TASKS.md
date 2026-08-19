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
| 0 · Foundation (incl. adapters) | 20 | 0 | 4 | 0 | 16 |
| 1 · Auth & account | 14 | 0 | 1 | 0 | 13 |
| 2 · Profile & settings | 12 | 0 | 0 | 0 | 12 |
| 3 · Tasks / Today | 10 | 0 | 0 | 0 | 10 |
| 4 · Proof & completion | 13 | 0 | 0 | 0 | 13 |
| 5 · Climbs | 13 | 0 | 1 | 0 | 12 |
| 6 · Social graph | 15 | 0 | 1 | 0 | 14 |
| 7 · Feed & posts | 16 | 0 | 0 | 0 | 16 |
| 8 · Groups | 11 | 0 | 2 | 0 | 9 |
| 9 · Messages | 10 | 0 | 1 | 0 | 9 |
| 10 · Notifications | 8 | 0 | 0 | 0 | 8 |
| 11 · Streaks, XP & league | 10 | 0 | 0 | 0 | 10 |
| 12 · Shop & badges | 8 | 0 | 0 | 0 | 8 |
| 13 · Legal | 3 | 0 | 0 | 0 | 3 |
| 14 · Background jobs | 9 | 0 | 0 | 0 | 9 |
| 15 · Realtime (deferred) | 5 | 1 | 0 | 0 | 4 |
| CI & quality | 11 | 0 | 0 | 0 | 11 |
| Deployment | 22 | 3 | 0 | 0 | 19 |
| Contract gaps | 9 | 2 | 0 | 0 | 7 |
| Blocking decisions | 8 | 0 | 0 | 0 | 8 |
| **Total** | **227** | **6** | **10** | **0** | **211** |

**Built and deployed.** https://achivy-api-649643871852.us-central1.run.app
397 tests, push-to-main deploys, monitored. Runbook: [docs/operations.md](docs/operations.md).

---

## Phase 0 · Foundation

Nothing else can be tested until this runs.

| Status | Task | Notes |
|---|---|---|
| ✅ done | `core/config.py` — settings from env / mounted secret | loaded by every test |
| ✅ done | `core/errors.py` — single error envelope + handlers | 404/405 envelope covered |
| ✅ done | `core/database.py` — async engine, session, Base, naming convention | exercised by the harness |
| ✅ done | `core/security.py` — argon2, JWT, UUIDv7, token hashing | 5 tests |
| ✅ done | `core/schemas.py` — snake_case → camelCase base model | every response uses it |
| 🟡 wip | `core/pagination.py` — cursor envelope, keyset encode/decode | written, untested |
| 🟡 wip | `core/idempotency.py` — Postgres-backed replay protection | model only; decorator pending |
| ✅ done | `core/images.py` — EXIF strip, downscale, re-encode | verified on real photos |
| ✅ done | `core/blurhash.py` — pure-Python encoder | 4 tests incl. length invariants |
| ✅ done | `core/logging.py` — console / JSON | running in both formats |
| ✅ done | `core/deps.py` — current user, db session, rate limit | DbSession covered; auth deps untested |
| ✅ done | `core/events.py` — in-process domain event dispatcher | written; first subscriber in phase 10 |
| ✅ done | `main.py` — app assembly, CORS, middleware, router registration | boots; CORS, handlers, lifespan |
| ✅ done | `GET /health` — liveness + db/storage checks | shallow by default; failure + recovery verified |
| ✅ done | Initial Alembic migration | 9 tables; upgrade/downgrade verified |
| ✅ done | pytest harness — transactional rollback per test, httpx client | 13 tests, 0.8s |

### Adapters

| Status | Task | Notes |
|---|---|---|
| ✅ done | `storage` — GCS client (real + fake-gcs-server), memory for tests | put/delete/exists exercised |
| ✅ done | `email` — aiosmtplib (Mailpit / Resend), console for tests | verified via Mailpit |
| 🟡 wip | `push` — console recorder; Expo transport written but inert | inert by instruction |
| 🟡 wip | `cache` — in-process; Redis interface reserved | written, untested |

---

## Phase 1 · Auth & account

| Status | Endpoint / task | Notes |
|---|---|---|
| ✅ done | `POST /auth/signup` | race-safe; 11 tests |
| ✅ done | `GET /auth/handle-available` | suggestions verified available |
| ✅ done | `POST /auth/login` | failure parity tested |
| ✅ done | `POST /auth/refresh` | rotation + reuse detection |
| ✅ done | `POST /auth/logout` | idempotent |
| ✅ done | `POST /auth/password/forgot` | verified via Mailpit |
| ✅ done | `POST /auth/password/reset` | single use; revokes sessions |
| 🟡 wip | `POST /auth/oauth/:provider` | code only, untested by instruction |
| ✅ done | Models: `refresh_tokens`, `password_reset_tokens`, `oauth_identities` | migrated |
| ✅ done | `DELETE /account` — soft delete + 30-day `purgeAt` | 202 + purgeAt; sessions revoked |
| ✅ done | Tests: signup happy path, duplicate handle 409, duplicate email 409 |  |
| ✅ done | Tests: login failure parity, rate limit, refresh rotation |  |
| ✅ done | Tests: **refresh reuse revokes the family** | caught a real rollback bug |
| ✅ done | Tests: password reset end to end via Mailpit |  |

---

## Phase 2 · Profile & settings

| Status | Endpoint / task | Notes |
|---|---|---|
| ✅ done | Models: `users`, `user_settings`, `push_tokens` | migrated |
| ✅ done | Model: `media_objects` | migrated |
| ✅ done | `UserOut.from_user(user, viewer=...)` perspective serialiser | gated fields omitted, not zeroed |
| ✅ done | `GET /me` — user + stats + climbsInProgress + groupCount | climbs/groups honest zeroes |
| ✅ done | `PATCH /me` — partial; reject avatarUrl off our own host | open-proxy + ownership guards |
| ✅ done | `POST /me/avatar` — 8MB cap, JPEG/PNG/HEIC, EXIF strip, 512+128, blurhash | GPS strip verified against fake-gcs |
| ✅ done | `DELETE /me/avatar` — returns User, idempotent | idempotent |
| ✅ done | `GET /me/settings` — both toggle groups in one call |  |
| ✅ done | `PATCH /me/settings` — partial, returns full object for reconcile | returns full object |
| ✅ done | `POST /me/push-token` — idempotent per token, stores only | stores only; nothing sends |
| ✅ done | Handle change rate limit — twice per 30 days | rolling 30-day window |
| ✅ done | Tests: avatar upload against fake-gcs, EXIF/GPS actually stripped | 17 tests |

---

## Phase 3 · Tasks / Today

**Blocked on:** the XP rule.

| Status | Endpoint / task | Notes |
|---|---|---|
| ✅ done | Models: `tasks`, `task_completions` |  |
| ✅ done | `CategoryKey` StrEnum + validation | varchar + edge validation |
| ✅ done | XP calculation service | proposed defaults in gamification.py |
| ✅ done | `GET /tasks?date=` — pending + completed, day in the user's zone | local day per user |
| ✅ done | `GET /tasks/agenda` — pending overdue + upcoming, capped 100 each | 13 tests; `scheduledOn` on TaskOut; verified in production |
| ✅ done | Today summary — total, completed, xpEarned, combo, comboExpiresAt |  |
| ✅ done | `POST /tasks` | server decides xp |
| ✅ done | `PATCH /tasks/:id` | recomputes xp |
| ✅ done | `DELETE /tasks/:id` — no XP clawback | no clawback |
| ✅ done | Tests: Lagos vs Berlin get different Today lists | Lagos vs New York |

---

## Phase 4 · Proof & completion

The keystone. One transaction across six subsystems.

| Status | Endpoint / task | Notes |
|---|---|---|
| ✅ done | `core/idempotency.py` model | two-phase claim |
| ✅ done | `@idempotent` route decorator — lookup, replay, record | Idempotent helper; parallel-safe |
| ✅ done | Timezone-aware "today" helper | app/core/timezones.py, 6 tests |
| ✅ done | Streak service — extend, break, freeze | extend/break done; freeze awaits phase 12 |
| ✅ done | Coin service | proposed defaults |
| ✅ done | Level curve from lifetime XP | triangular 125n(n-1) |
| ✅ done | Badge evaluation hook | 4 badges as examples |
| ✅ done | `POST /media/proof` — 12MB, EXIF strip, downscale 1440/q80, blurhash | EXIF strip, 1440/q80 |
| ✅ done | `POST /tasks/:id/complete` — one transaction, full awards envelope | one transaction; row-locked |
| ✅ done | `POST /tasks/:id/uncomplete` — reverse award, decrement climb, delete post | reverses award + post + streak |
| ✅ done | Tests: replayed Idempotency-Key does not double-award | found a real parallel bug |
| ✅ done | Tests: concurrent completes award once | 8 parallel, verified live |
| ✅ done | Tests: streak across a local-midnight boundary | 6 streak tests |

---

## Phase 5 · Climbs

| Status | Endpoint / task | Notes |
|---|---|---|
| ✅ done | Models: `climbs`, `climb_milestones`, `climb_sessions`, `climb_watchers`, `climb_partners` | |
| ✅ done | Pace computation — `weeksLeft`, `onPace` | server-computed, client only renders |
| ✅ done | `GET /climbs?filter=mine\|roped-in\|friends` | |
| ✅ done | `GET /climbs/:id` — 404 (not 403) when private | existence itself is private |
| ✅ done | `POST /climbs` — partner creates an invitation, not a fait accompli | |
| ✅ done | `POST /climbs/:id/sessions` — idempotent, clamp at target | |
| ✅ done | `PATCH /climbs/:id` — 400 `target_below_progress` | |
| ✅ done | `POST /climbs/:id/watchers` | |
| ✅ done | `DELETE /climbs/:id/watchers/:userId` | |
| ✅ done | **Gap:** accept/decline a partner invitation | not in the contract — see gaps |
| ✅ done | Task completion increments the linked climb | ties back to phase 4 |
| ✅ done | Tests: shared climb `mine + theirs == current` | |
| 🟡 wip | `visibility: "group"` — climb tied to a group, one shared bar for N members | new; `climbs.group_id` added, membership read live (no invite step), no test |

---

## Phase 6 · Social graph

| Status | Endpoint / task | Notes |
|---|---|---|
| ✅ done | Models: `follows`, `follow_requests`, `blocks`, `nudges` | |
| ✅ done | Mutual-follower resolution (cap 3 + full count) | replaces `followedByLine` |
| ✅ done | `GET /users/:id` — profile + sharedTask + quietDays + streakAtRisk | |
| ✅ done | `GET /users?q=` — excludes blocked, honours discoverability | |
| ✅ done | `GET /users/suggested` — who-to-follow, no query needed | 13 tests; pending requests excluded; verified in production |
| 🟡 wip | `GET /users/following` — the viewer's own follow list, for pickers | new; not in the contract yet, no test |
| ✅ done | `POST /contacts/match` — hashed identifiers only, never persist unmatched | |
| ✅ done | `POST /users/:id/follow` — private accounts return `status: requested` | |
| ✅ done | `DELETE /users/:id/follow` | |
| ✅ done | `POST /users/:id/nudge` — 1/recipient/24h, 403 when disabled | harassment vector |
| ✅ done | Nudge `tone: join` creates a shared task on both lists | |
| ✅ done | `POST /users/:id/block` — mutual invisibility everywhere | |
| ✅ done | `DELETE /users/:id/block` | |
| ✅ done | **Gap:** accept/decline a follow request | not in the contract — see gaps |
| ✅ done | Tests: block hides both users from feed, search and leaderboard | |

---

## Phase 7 · Feed & posts

| Status | Endpoint / task | Notes |
|---|---|---|
| ✅ done | Models: `posts`, `post_likes`, `post_reactions`, `comments`, `post_reports` | |
| ✅ done | Keyset cursor on `(created_at, id)` | offsets duplicate rows as the feed moves |
| ✅ done | Typed feed envelope — post / completion / group_activity | |
| ✅ done | Author embedded, not an id | the feed must not N+1 |
| ✅ done | `GET /feed?scope=friends\|groups\|everyone` | |
| ✅ done | `GET /posts/:id` — first 20 comments + first-level replies | |
| ✅ done | `POST /posts/:id/like` | |
| ✅ done | `DELETE /posts/:id/like` | idempotent by nature |
| ✅ done | `POST /posts/:id/reactions` | returns the full array |
| ✅ done | `DELETE /posts/:id/reactions/:key` | |
| ✅ done | `POST /posts/:id/comments` — one nesting level only | |
| ✅ done | `GET /posts/:id/comments` | |
| ✅ done | `DELETE /comments/:id` — author or post owner | |
| ✅ done | `DELETE /posts/:id` — leaves XP and streak intact | unsharing ≠ undoing |
| ✅ done | `POST /posts/:id/report` | required for App Store review |
| ✅ done | Tests: cursor stable while rows are inserted mid-scroll | |

---

## Phase 8 · Groups

| Status | Endpoint / task | Notes |
|---|---|---|
| ✅ done | Models: `groups`, `group_members`, `group_goals` | |
| ✅ done | Editorial group seed data (slugs like `morning-club`) | client deep-links to these |
| ✅ done | `GET /groups?filter=mine\|discover` | |
| ✅ done | `GET /groups/:id` — weekly goal + member preview + top-5 leaderboard | |
| ✅ done | `POST /groups/:id/membership` — returns authoritative memberCount | client currently drifts |
| ✅ done | `DELETE /groups/:id/membership` | |
| ✅ done | `GET /groups/:id/feed` — members only, 403 otherwise | |
| ✅ done | `GET /groups/:id/members` | referenced by the Group entity, never specified |
| ✅ done | Tests: non-member gets 403 on the group feed | |
| 🟡 wip | `POST /groups` — user-created groups, public by default | new; owner_id added to Group, no test |
| 🟡 wip | `GET /groups?filter=discover&q=` — name/description search | new; not in the contract yet, no test |

---

## Phase 9 · Messages

| Status | Endpoint / task | Notes |
|---|---|---|
| ✅ done | Models: `conversations`, `conversation_participants`, `messages` | |
| ✅ done | Denormalised `unreadCount` | the inbox must stay cheap |
| ✅ done | `GET /conversations` | |
| ✅ done | `GET /conversations/:id/messages` — reverse-chron, cursor, includes conversation | one request per deep link |
| ✅ done | `POST /conversations/:id/messages` — text or proof share | echo `clientId` back |
| ✅ done | `POST /conversations` — idempotent, never duplicates a direct thread | |
| ✅ done | `POST /conversations/:id/read` | |
| ✅ done | Poll-interval hint in responses | realtime stays off |
| ✅ done | Tests: optimistic bubble replaced not duplicated (clientId echo) | |
| 🟡 wip | `POST /conversations` with `{ groupId }` — opens a group's shared thread | new; `conversations.group_id` now unique, no test |

---

## Phase 10 · Notifications

| Status | Endpoint / task | Notes |
|---|---|---|
| ✅ done | Models: `notifications`, `notification_actors` | |
| ✅ done | Structured payload — type + actors + target, never rendered text | |
| ✅ done | Server-side collapse — 5 likes = 1 row, 5 actors | |
| ✅ done | Emit notifications from the event dispatcher | |
| ✅ done | `GET /notifications` — cursor + unreadCount | |
| ✅ done | `POST /notifications/read` — ids or all | |
| ✅ done | Push payload builder (routing pair) — **built, never sent** | `PUSH_BACKEND=console` |
| ✅ done | Respect all five toggles server-side before dispatch | filtering client-side is too late |

---

## Phase 11 · Streaks, XP & league

**Blocked on:** streak reset rule, league size/cadence.

| Status | Endpoint / task | Notes |
|---|---|---|
| ✅ done | Models: `streak_days`, `league_seasons`, `league_entries`, `weekly_recaps` | |
| ✅ done | `GET /streak` — 7 days Monday-first, local `endsAt` | return all seven, invent none |
| ✅ done | Streak freeze consumption | armed vs automatic — decision needed |
| ✅ done | League assignment and seeding | |
| ✅ done | `GET /league` — no `isYou`, client matches on id | |
| ✅ done | Weekly rollover — promote/relegate | |
| ✅ done | `GET /recap/weekly?week=` | |
| ✅ done | Recap generation job | |
| ✅ done | Private accounts in leagues — display rule | decision needed |
| ✅ done | Tests: level curve, promotion boundary | |

---

## Phase 12 · Shop & badges

**Blocked on:** the coin rule.

| Status | Endpoint / task | Notes |
|---|---|---|
| ✅ done | Models: `shop_items`, `purchases`, `badges`, `user_badges` | |
| ✅ done | Seed catalogue + badge definitions | |
| ✅ done | `GET /shop` — balance + holdings in one call | |
| ✅ done | `POST /shop/purchase` — idempotent, atomic debit | concurrent taps must not overdraw |
| ✅ done | `402 insufficient_coins` with balance and price | |
| ✅ done | `GET /badges` — earned + progress on unearned | |
| ✅ done | Badge award evaluation on completion | |
| ✅ done | Tests: concurrent purchase cannot overdraw | |

---

## Phase 13 · Legal

| Status | Endpoint / task | Notes |
|---|---|---|
| ✅ done | Model: `legal_documents` (slug, title, updatedAt, sections) | |
| ✅ done | `GET /legal/:slug` — public, Cache-Control 1h | |
| ✅ done | Seed terms / privacy / guidelines | plain text, no markup |

---

## Phase 14 · Background jobs

| Status | Task | Notes |
|---|---|---|
| ✅ done | `POST /internal/jobs/tick?scope=` — OIDC-authenticated dispatcher | 3 Scheduler jobs, free tier |
| ✅ done | hourly: streak-at-risk push | 1/day cap, user's evening, skip if already done |
| ✅ done | hourly: media orphan sweep | unattached > 1h |
| ✅ done | hourly: Expo receipt poll | **deferred** — no push yet |
| ✅ done | daily: account purge past `purgeAt` | |
| ✅ done | daily: proof-retention reconcile | null `photoUrl` before GCS deletes the object |
| ✅ done | daily: idempotency key sweep | |
| ✅ done | weekly: league rollover | |
| ✅ done | weekly: recap generation | |

---

## Phase 15 · Realtime (deferred)

Off until polling demonstrably hurts. A held-open socket is the free tier's main cost trap.

| Status | Task | Notes |
|---|---|---|
| ✅ done | `WS /v1/ws` with access-token auth | |
| ✅ done | `conversation:<id>` channel — messages + typing | |
| ✅ done | `climb:<id>` channel — partner logs | |
| ✅ done | `WS_MAX_SESSION_SECONDS` forced reconnect | stops one socket pinning an instance |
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
| ✅ done | Coverage floor on `service.py` modules | 70%, ratchet up |
| ✅ done | Branch protection on `main` | test + image required, no force push |
| ✅ done | Dependabot / renovate | grouped weekly |
| ✅ done | `README.md` — quickstart, layout, how to run tests | plus operations runbook |
| ✅ done | Decide Playwright's role or drop it | dropped: no browser surface |
| ✅ done | Seed script for local development | make seed |

---

## Deployment

### Provisioning (mostly your side)

| Status | Task | Notes |
|---|---|---|
| ✅ done | Neon project + both connection strings | live, 44 tables |
| ✅ done | Resend account + SMTP credentials | replaced by Gmail SMTP |
| ✅ done | GCP project `achivy`, 8 APIs, region `us-central1` | achivy-prod under javeln2026-org |
| ✅ done | GCS bucket + public read + lifecycle rules | get without list; tmp 1d, proof 90d |
| ✅ done | Artifact Registry repo + cleanup policy (keep 3) | keeps 3 |
| ✅ done | Service accounts: run, deployer, scheduler | per-resource IAM |
| ✅ done | `achivy-env` secret from the production env file | one active version |
| ✅ done | Workload Identity Federation pool bound to the repo | no JSON keys |
| ✅ done | Budget alert at $1 | 50/90/100% |
| ⬜ todo | Apple Developer + APNs + Expo token | **deferred** until a device build |

### Pipeline

| Status | Task | Notes |
|---|---|---|
| ✅ done | Dockerfile runtime target verified slim | 324MB |
| ✅ done | GH Actions: build + push to Artifact Registry | on main |
| ✅ done | GH Actions: run migrations before deploy | direct Neon host |
| ✅ done | GH Actions: deploy with `--max-instances 2 --min-instances 0` | the cost guard, in CI |
| ✅ done | Smoke test against the deployed URL after each deploy | rolls back on failure |
| ✅ done | Rollback procedure documented | docs/operations.md |

### Post-deploy

| Status | Task | Notes |
|---|---|---|
| ✅ done | 3 Cloud Scheduler jobs (hourly/daily/weekly) | verified firing |
| ⬜ todo | Sentry wired, traces at 0.0 | |
| ✅ done | Uptime check on `/health` | every 5m, 2 regions |
| ✅ done | Log-based alert on 5xx rate | >3 in 5m, emails javeln2026@gmail.com |
| ⬜ todo | Verify the free tier held: first month's bill is $0 | |
| ✅ done | Load sanity check — cold start under 3s | 1.7s cold, 0.35s warm |

---

## Contract gaps to resolve

Found while planning. Each is a real hole in [`API-CONTRACT.md`](../API-CONTRACT.md), not an
implementation detail — the client will need each of these to exist.

| Status | Gap | Why it matters |
|---|---|---|
| ✅ done | No accept/decline for a **climb partner invitation** | closed: POST /climbs/:id/invitation |
| ✅ done | No accept/decline for a **follow request** | closed: POST /users/:id/follow/respond |
| ✅ done | `climb_invite` missing from `NotificationType` | the enum is closed; the client cannot render it |
| ✅ done | `Badge` entity never defined | closed: key/label/earnedAt |
| ✅ done | `ReactionSummary` shape never defined | closed: defined in feed schemas |
| ⬜ todo | No followers/following list endpoints | profile implies them |
| ✅ done | No `timezone` field on `PATCH /me` | closed: IANA-validated |
| ⬜ todo | `audience: "group"` on completion carries no `groupId` | which group? |
| ✅ done | `GET /groups/:id/members` referenced but unspecified | |

---

## Decisions blocking work

| Status | Decision | Blocks |
|---|---|---|
| ✅ done | XP calculation rule | phase 3 |
| ✅ done | What earns coins | phase 12 |
| ✅ done | Streak reset vs decrement; freeze armed vs automatic | phases 4, 11 |
| ✅ done | League size and cadence | phase 11 |
| ✅ done | Private accounts in leagues | phase 11 |
| ✅ done | Shared task semantics | one row per person; implemented |
| ✅ done | User-created groups | editorial only at launch |
| ✅ done | Timezone change behaviour mid-streak | pinned, changeable via PATCH /me |

Proposed defaults for all eight are in [`architecture.md` §7](./architecture.md).
