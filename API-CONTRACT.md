# Achivy API Contract

> **v1 draft · 18 Aug 2026**

The complete server contract for the Achivy mobile client. Every entity, endpoint, payload and
behaviour below is derived from screens and stores that already exist in the app, so a backend
built to this document drops in without reshaping the frontend.

| | |
|---|---|
| **Base** | `https://api.achivy.app/v1` |
| **Auth** | Bearer JWT |
| **Encoding** | `application/json; charset=utf-8` |
| **Casing** | camelCase |

---

## Table of contents

- [Foundations](#foundations)
  - [Conventions](#conventions)
  - [The presentation boundary](#the-presentation-boundary)
  - [Errors](#errors)
- [Entities](#entities)
  - [Core entities](#core-entities)
  - [Enumerations](#enumerations)
- [Endpoints](#endpoints)
  - [Auth & account](#auth--account)
  - [Profile & settings](#profile--settings)
  - [Tasks — Today](#tasks--today)
  - [Proof & completion](#proof--completion)
  - [Climbs](#climbs)
  - [Feed & posts](#feed--posts)
  - [Friends & nudges](#friends--nudges)
  - [Groups](#groups)
  - [Messages](#messages)
  - [Notifications](#notifications)
  - [Streaks, XP & league](#streaks-xp--league)
  - [Shop & badges](#shop--badges)
  - [Legal documents](#legal-documents)
- [Delivery](#delivery)
  - [Realtime & push](#realtime--push)
  - [Open decisions](#open-decisions)

---

# Foundations

## Conventions

These hold for every endpoint. Where a rule below conflicts with an individual endpoint, the
endpoint is wrong and should be corrected.

### Authentication

All endpoints require `Authorization: Bearer <accessToken>` except those marked **public** in
their header. Access tokens are short-lived (15 minutes); refresh tokens last 60 days and rotate
on every use — a refresh token may be redeemed exactly once, and reuse of a spent token
invalidates the whole family and forces re-login.

### Identifiers

Every id is an opaque string. The client never parses, sorts or constructs one. Use UUIDv7 for
user-generated rows and stable slugs for editorial rows (`morning-club`, `half-marathon`), which
the client already deep-links to.

### Timestamps

Every time is ISO-8601 with an explicit UTC offset — `2026-08-18T07:12:04Z`. Fields naming an
instant end in `At`. The server never sends a formatted or relative time; see
[the presentation boundary](#the-presentation-boundary).

### Pagination

List endpoints are cursor-paginated. Request `?limit=20&cursor=<opaque>`; `limit` defaults to 20
and caps at 50. Every list responds in the same envelope:

```json
{
  "data": [ ... ],
  "nextCursor": "eyJpZCI6IjAxOTIu..."   // null when the list is exhausted
}
```

### Idempotency

Any request that moves XP, coins, or streak state accepts an `Idempotency-Key` header. Replaying a
key within 24 hours returns the original response without re-applying the effect. The client sends
one on task completion, proof upload and shop purchases — a flaky connection on the subway must
not double-charge coins or double-award XP.

---

## The presentation boundary

The mock data currently in the app conflates data with presentation. Those shapes were convenient
for a prototype and are wrong for an API. **Read this section before writing any response
serialiser** — it is where an otherwise-correct backend will break the client.

The server must never send these. Each is computed by the client at render time.

| Do not send | Send instead | Why |
|---|---|---|
| `tone` | `category` | `tone` is a theme token (accent, streak, neutral). The client maps category → tone so a palette change ships without a migration. |
| `timeAgo`, `time`<br>`"18 min ago"`, `"3h"` | `createdAt` | Relative strings are stale the moment they're cached, can't be localised, and are wrong after a timezone change. The client formats from the instant. |
| `time`<br>`"7:00"`, `"Anytime"` | `dueAt`, `allDay` | One display string hiding two facts. `dueAt: null` + `allDay: true` is the "Anytime" case. |
| `followedByLine`<br>`"Followed by Priya and 6 others"` | `mutualFollowers[]`,<br>`mutualFollowerCount` | Pre-rendered prose can't be pluralised, translated, or made tappable. |
| `from: "me" \| "them"`<br>`isYou: true` | `senderId`, `userId` | Perspective belongs to the reader, not the record. The client compares against the authenticated user. A cached `"me"` is a data leak waiting to happen. |
| `groupIcon` (a component) | `iconKey` | A string from a fixed vocabulary the client maps to a glyph. |
| Notification text,<br>icon colours | `type`, `actors[]`, `target` | The client owns copy and colour. Sending rendered strings means shipping a server release to fix a typo. |

**XP, coins and streaks are server-authoritative.** The client displays what it is given and never
computes a balance. Any mutation that changes them returns the new values in its response — see
[Proof & completion](#proof--completion) — so the UI updates from one round trip rather than
guessing and reconciling later.

---

## Errors

One envelope for every failure. `code` is a stable machine string the client branches on;
`message` is human-readable fallback copy and is never parsed.

```json
{
  "error": {
    "code": "handle_taken",
    "message": "That handle is already in use.",
    "field": "handle"       // present only on validation failures
  }
}
```

| Status | Code | Meaning |
|---|---|---|
| 400 | `validation_failed` | Malformed body; `field` names the offender. |
| 401 | `token_expired` | Access token past expiry. Client refreshes and retries once. |
| 401 | `token_invalid` | Signature or family invalid. Client clears session and routes to login. |
| 403 | `forbidden` | Authenticated but not permitted — a private climb, someone else's task. |
| 404 | `not_found` | Also returned instead of 403 where existence itself is private. |
| 409 | `handle_taken` | Handle claimed between the availability check and signup. |
| 409 | `already_completed` | Task completed already; response carries current state. |
| 402 | `insufficient_coins` | Purchase exceeds balance. Body includes `balance` and `price`. |
| 413 | `file_too_large` | Proof photo over 12 MB. |
| 429 | `rate_limited` | Includes `Retry-After` in seconds. |
| 500 | `internal` | Client shows a generic retry affordance. |

---

# Entities

## Core entities

Field names match what the client already consumes. **required** marks fields that are always
present; everything else may be null or omitted.

### User

The authenticated user and other people share one shape. Fields the viewer isn't entitled to
(a private account's stats) are omitted rather than zeroed.

| Field | Type | Notes |
|---|---|---|
| `id` | string | **required** |
| `name` | string | **required** Display name, e.g. `"Maya Okonjo"`. |
| `handle` | string | **required** Stored without `@`; the client renders the sigil. |
| `bio` | string | Max 160 chars. |
| `avatarUrl` | string \| null | Null falls back to initials on `avatarTint`. |
| `avatarBlurhash` | string \| null | Client shows this while the image loads. |
| `avatarTint` | string \| null | Hex, chosen in Edit Profile. Null = deterministic from name. |
| `level` | integer | Derived from lifetime XP. |
| `xp` | integer | Lifetime total. |
| `streak` | integer | Current consecutive days. |
| `goalsCompleted` | integer | Lifetime finished tasks. |
| `following` | boolean | Viewer → this user. Absent on self. |
| `followsYou` | boolean | This user → viewer. |
| `mutualFollowers` | User[] | Capped at 3, for the "Followed by …" line. |
| `mutualFollowerCount` | integer | Full count, for the "and N others" tail. |
| `isPrivate` | boolean | Mirrors that user's privacy setting. |

### Task

A single item on someone's Today list.

| Field | Type | Notes |
|---|---|---|
| `id` | string | **required** |
| `title` | string | **required** Max 120 chars. |
| `category` | CategoryKey | **required** See [enumerations](#enumerations). |
| `xp` | integer | **required** Award on completion. Server decides the value. |
| `dueAt` | string \| null | Null with `allDay: true` renders as "Anytime". |
| `allDay` | boolean | **required** |
| `completed` | boolean | **required** |
| `completedAt` | string \| null | |
| `requiresProof` | boolean | True routes the client to the camera on completion. |
| `shareToFeed` | boolean | Whether completing this posts to the feed. |
| `climbId` | string \| null | Completion increments this climb. |
| `sharedWith` | User \| null | Present for a shared task ("Gym with Theo"). |
| `scheduledOn` | string | **required** Date only. The local day this belongs to — always set, including for "Anytime" tasks, so the client can group past/today/upcoming. |

### Climb

A long-running goal that tasks feed into.

| Field | Type | Notes |
|---|---|---|
| `id` | string | **required** |
| `title` | string | **required** |
| `description` | string | |
| `category` | CategoryKey | **required** |
| `measure` | `"count"` \| `"milestones"` \| `"streak"` | **required** |
| `current` | integer | **required** |
| `target` | integer | **required** |
| `unit` | string | **required** `"runs"`, `"books"`, `"sessions"`. |
| `visibility` | `"friends"` \| `"partner"` \| `"private"` \| `"group"` | **required**. `"group"` is new, see below. |
| `finishBy` | string \| null | Date only, `2026-10-12`. |
| `weeksLeft` | integer \| null | Server-computed from `finishBy`. |
| `onPace` | `"ahead"` \| `"on pace"` \| `"behind"` \| null | Server-computed. Client only renders it. |
| `shared` | SharedClimb \| null | Present when `visibility` is `partner`. |
| `group` | GroupClimb \| null | Present when `visibility` is `group`. New, not yet tested — see TASKS.md Phase 5. |
| `milestones` | Milestone[] | Ordered. Exactly one may have `next: true`. |
| `watchers` | User[] | People notified when you log or miss. |

#### SharedClimb, GroupClimb & Milestone

```jsonc
SharedClimb {
  "partner": User,
  "mine": 34,              // viewer's contribution
  "theirs": 27,            // partner's contribution; mine + theirs == current
  "recent": [
    { "userId": "u_theo", "name": "Theo", "note": "lunchtime session", "loggedAt": "2026-08-18T12:04:00Z" }
  ]
}

// The N-person equivalent of SharedClimb — one bar, everyone's own total
// against it. Membership is read live from the group, so it always matches
// who's currently in it; there's no separate invite/accept step like
// SharedClimb's partner has.
GroupClimb {
  "groupId": "g_morning-club",
  "groupName": "Morning Club",
  "contributors": [
    { "user": User, "contribution": 18 }   // sorted highest first; sum == current
  ],
  "recent": [ RecentLog ]
}

Milestone { "id": "m3", "label": "15k long run", "done": false, "next": true }
```

### Post

A completed task shared to the feed. Proof photo optional.

| Field | Type | Notes |
|---|---|---|
| `id` | string | **required** |
| `author` | User | **required** Embedded, not an id — the feed must not N+1. |
| `createdAt` | string | **required** |
| `caption` | string | Max 280 chars. Defaults to the completed task's title when the client sends none — a post never renders blank. |
| `category` | CategoryKey | **required** Renders as the corner tag. |
| `photoUrl` | string \| null | Null renders the text-only completion row. |
| `photoBlurhash` | string \| null | Required whenever `photoUrl` is set. |
| `authorStreak` | integer | The "Day 41" byline. |
| `xp` | integer | XP this post earned. |
| `climb` | `{ id, title }` \| null | |
| `likeCount` | integer | **required** |
| `liked` | boolean | **required** Viewer's own state. |
| `commentCount` | integer | **required** |
| `topComment` | Comment \| null | The one-line preview under the photo. |
| `reactions` | ReactionSummary[] | Flame / thumbs-up / sparkles with counts and viewer state. |

### Comment

```jsonc
{
  "id": "c2",
  "author": User,
  "body": "what time did you get in the water",
  "createdAt": "2026-08-18T06:51:00Z",
  "replyCount": 1,
  "replies": [ Comment ]        // one level only; no deeper nesting
}
```

### Group, Conversation, Message

```jsonc
Group {
  "id": "morning-club",
  "name": "Morning Club",
  "description": "Up before 7am, proof or it didn't happen.",
  "iconKey": "glass",
  "memberCount": 128,
  "joined": true,
  "isOwner": false,              // true for a group you created — false for the editorial ones
  "weeklyGoal": { "done": 23, "target": 25, "label": "tasks before 9am" },
  "members": [ User ]           // first 8; full list via /groups/:id/members
}

Conversation {
  "id": "cv_theo",
  "kind": "direct",             // "direct" | "group"
  "title": "Theo Alvarez",      // group name, or the other person's name
  "iconKey": null,              // group conversations only
  "participants": [ User ],
  "lastMessage": { "preview": "6am tomorrow? no excuses", "senderId": "u_theo", "sentAt": "..." },
  "unreadCount": 1
}

Message {
  "id": "m3",
  "senderId": "u_maya",
  "sentAt": "2026-08-18T07:14:00Z",
  "type": "proof",              // "text" | "proof"
  "text": null,                 // set when type is "text"
  "proof": {                    // set when type is "proof"
    "postId": "p_9f2",
    "title": "Run 5k before work",
    "completedAt": "2026-08-18T07:12:00Z",
    "xp": 35,
    "photoUrl": "https://...",
    "photoBlurhash": "L6PZfSi_..."
  }
}
```

---

## Enumerations

Closed vocabularies. The client maps each to an icon and label, so adding a value requires a
client release — treat these as versioned.

### CategoryKey

Drives the task/climb icon. The client has a glyph for each and falls back to a neutral circle on
anything unknown.

`health` · `fitness` · `education` · `work` · `money` · `home` · `creative` · `social` · `life` · `none`

### NotificationType

`friend_completed` · `badge_earned` · `post_comment` · `post_reaction` · `new_follower` ·
`nudge_received` · `group_goal_met` · `streak_at_risk` · `climb_partner_logged` · `climb_invite` ·
`message_received` · `day_not_started` · `tasks_pending`

### ReactionKey

`flame` · `thumbs_up` · `sparkles`

### Other closed sets

| Name | Values |
|---|---|
| `ClimbMeasure` | count · milestones · streak |
| `ClimbVisibility` | friends · partner · private |
| `NudgeTone` | kind · competitive · join |
| `PostAudience` | friends · group · everyone |
| `ShopItemKey` | streak-freeze · gold-frame · xp-boost · confetti |
| `LegalDocSlug` | terms · privacy · guidelines |

---

# Endpoints

## Auth & account

Signup is a three-step wizard client-side but a single request — the client collects everything
before submitting, so partial accounts never exist.

### `POST /auth/signup` · public

Creates the account and returns a live session. `agreedToTerms` must be `true`; the client gates
its button on the checkbox.

**Request**

```json
{
  "email": "maya@hey.com",
  "name": "Maya Okonjo",
  "handle": "mayao",
  "password": "........",
  "agreedToTerms": true
}
```

`handle` has no leading `@`; `password` is min 8 chars.

**201 Response**

```json
{
  "accessToken": "eyJhbGciOi...",
  "refreshToken": "rt_8f21...",
  "expiresIn": 900,
  "user": {}
}
```

`user` is a full `User`.

**Errors** — `409 handle_taken` · `409 email_taken` · `400 validation_failed` (weak password,
malformed handle).

### `GET /auth/handle-available?handle=mayao` · public

Live check as the user types on signup step 2. Debounced client-side to one call per 400 ms.
Rate-limit to 30/min per IP — this endpoint enumerates users.

```json
{ "available": false, "suggestions": ["mayao1", "maya_o"] }
```

### `POST /auth/login` · public

Body is `{ email, password }`. Returns the same session envelope as signup. "Remember me" is
purely client-side — it decides whether the refresh token goes to the keychain or to memory, so
the server ignores it.

`401 invalid_credentials` for both a wrong password and an unknown email — never reveal which.

### `POST /auth/oauth/:provider` · public

`:provider` is `apple` or `google`. The client performs the native flow and posts the resulting
identity token.

```json
{ "identityToken": "...", "nonce": "..." }
```

Returns the session envelope plus `"isNewUser": true` when the account was just created — the
client uses that to route into **Find friends** instead of the feed. Apple only returns a name on
first authorisation, so persist it then or it is lost.

### `POST /auth/refresh` · public

Body `{ refreshToken }`. Returns a fresh pair and invalidates the old one. Reuse of a spent token
revokes the family — treat it as theft.

### `POST /auth/logout`

Revokes the presented refresh token. Always `204`, even if already revoked.

### `POST /auth/password/forgot` · public

Body `{ email }`. Emails a 6-digit one-time code (15-minute expiry). Always returns `204`, whether
or not the address exists — the screen says "we'll email a code" regardless, and doing otherwise
leaks membership. Asking again retires any earlier code.

### `POST /auth/password/verify` · public

Body `{ email, code }`. `204` if the code is currently valid, without spending it — lets the app
confirm the code before asking for the new password. A wrong code is `401 token_invalid` and counts
as an attempt.

### `POST /auth/password/reset` · public

Body `{ email, code, password }`. Single-use code. Revokes all sessions on success. A code stops
working after 5 wrong guesses (even for the right code afterwards), so ask for a new one. Unknown
address, wrong, expired and locked codes all return the same `401 token_invalid`. A malformed code
(not 6 digits) is `400` with `field: "code"`.

### `POST /account/delete/code`

Signed in. Emails a 6-digit one-time code (15-minute expiry) to the account address to confirm a
deletion. `204`. Rate-limited.

### `POST /account/delete/request` · public

Body `{ email }`. For the website's Delete account page — people who no longer have the app. Emails a
6-digit code. Always `204`, whether or not the address has an account. Rate-limited per IP.

### `POST /account/delete/confirm` · public

Body `{ email, code }`. Spends the code and permanently deletes the account, exactly like
`POST /account/delete` (including removing the person's photos from storage). `204`. An unknown
address, wrong, expired or locked code all return the same `401 token_invalid`.

### `POST /account/delete`

Body `{ code }`. Permanently deletes the account **immediately** — the user row and everything that
hangs off it (sessions, posts, comments, messages, follows, blocks). There is no grace window and
nothing to recover; the email and handle are free to sign up with again. Returns `204`. A wrong,
expired or locked code (5 wrong guesses) is `401 token_invalid`. Replaces the old unconfirmed
`DELETE /account`, which no longer exists.

---

## Profile & settings

### `GET /me`

The authenticated user, plus the counters the You tab shows above the fold.

```json
{
  "user": {},
  "stats": { "goalsCompleted": 47, "streak": 12, "level": 6, "xp": 1840, "coins": 1120 },
  "climbsInProgress": { "count": 2, "titles": ["Half marathon", "12 books"] },
  "groupCount": 3
}
```

### `PATCH /me`

Edit Profile. Every field optional; send only what changed.

```jsonc
{
  "name": "Maya Okonjo",
  "handle": "mayao",
  "bio": "Trying to be a morning person.",
  "avatarUrl": "https://cdn.achivy.app/av/u_maya/8f21c4.jpg",   // from POST /me/avatar
  "avatarTint": "#3B82F6",
  "phoneNumber": "+44..."
}
```

Accepts an `avatarUrl` the client already obtained from the upload endpoint — **reject any value
not pointing at your own media host**, or this becomes an open image proxy.

Returns the updated `User`. Changing `handle` is rate-limited to twice per 30 days.

### Profile picture

Set from Edit Profile — tapping the avatar offers **Take photo**, **Choose from library** and,
when one is already set, **Remove photo**. The client crops square before uploading, so the server
receives a 1:1 image and never has to guess a crop.

Three fields work together and the precedence matters: `avatarUrl` wins when set; otherwise the
client draws the user's initial on `avatarTint`; if that is null too, it derives a tint
deterministically from the name so the same person is always the same colour.

### `POST /me/avatar`

`multipart/form-data`, field `file`. Max 8 MB, accepting JPEG, PNG and HEIC — iOS hands back HEIC
by default, so rejecting it would fail for most iPhone users.

**200 Response**

```json
{
  "avatarUrl": "https://cdn.achivy.app/av/u_maya/8f21c4.jpg",
  "avatarBlurhash": "LEHV6nWB2yk8pyo0adR*.7kCMdnj"
}
```

The server must, in this order:

1. **Strip all EXIF, GPS included** — a picture taken at home otherwise publishes a home address.
2. Re-encode to JPEG and resize to 512×512 (the profile avatar is 82pt, so this stays sharp at
   3×). Store a 128px variant for feed and list rows.
3. Compute the blurhash. It is not optional — every avatar surface in the client renders it while
   the image loads.
4. Write to a content-addressed path so a new upload gets a new URL. Reusing one leaves stale
   pictures in CDN and client caches for as long as they live.

This is upload-then-save, not one call. The client uploads immediately on pick, then sends the
returned `avatarUrl` with the rest of the form on Save. A picture uploaded but never saved is
orphaned — sweep media older than an hour with no owning row, the same rule proof photos use.

`413 file_too_large` · `415 unsupported_media_type` for anything that isn't one of the three
formats.

### `DELETE /me/avatar`

The **Remove photo** option. Clears `avatarUrl` and `avatarBlurhash`, and the client falls back to
initials on `avatarTint`. Returns the updated `User` rather than `204`, so every avatar on screen
re-renders from one response.

Idempotent — removing when none is set is a success, not a `404`.

### `GET /me/settings`

Both toggle groups in one call — Settings renders them on adjacent screens.

```json
{
  "notifications": {
    "pushEnabled": true, "nudges": true, "commentsAndReactions": true,
    "friendActivity": false, "weeklyRecap": true
  },
  "privacy": {
    "privateAccount": false, "showStreakOnProfile": true, "friendsCanNudge": true,
    "shareProofToFeed": true, "discoverableByPhone": false
  }
}
```

### `PATCH /me/settings`

Accepts a partial of either group. The client writes optimistically on toggle and reverts if the
call fails, so respond with the **full** settings object — not `204` — so it can reconcile.

```json
{ "privacy": { "privateAccount": true } }
```

### `POST /me/push-token`

Body `{ token, platform: "ios" | "android" }`. Called after the OS permission prompt and on every
token rotation. Idempotent per token.

---

## Tasks — Today

### `GET /tasks?date=2026-08-18`

The Today list. `date` defaults to the client's local day — pass it explicitly so a user in Lagos
and one in Berlin get their own days. Returns pending and completed together; the client splits
them.

```jsonc
{
  "date": "2026-08-18",
  "tasks": [ Task ],
  "summary": {
    "total": 6, "completed": 2, "xpEarned": 30, "comboMultiplier": 2,
    "comboExpiresAt": "2026-08-18T12:00:00Z"
  }
}
```

`comboExpiresAt` powers the "two more before noon keeps your ×2 combo alive" line. Send it `null`
when no combo is running.

### `GET /tasks/agenda`

Everything still pending outside today — the Past and Later tabs. Both lists are
pending-only and capped at 100; a personal list running past a hundred overdue items has a
bigger problem than pagination. The split follows the caller's own local day.

```jsonc
{
  "overdue":  [ Task ],   // newest miss first
  "upcoming": [ Task ]    // soonest first
}
```

### `POST /tasks`

The Add task sheet.

```jsonc
{
  "title": "Swim 20 laps",
  "category": "health",
  "dueAt": "2026-08-18T07:00:00Z",   // null for "Anytime"
  "allDay": false,
  "requiresProof": true,
  "shareToFeed": true,
  "climbId": "half-marathon"         // optional — "count it toward a climb"
}
```

The server sets `xp`, not the client. Base value by category, adjusted for proof requirement and
any active boost. Returns the created `Task`.

### `PATCH /tasks/:id`

Edit title, category, schedule, or climb link. Returns the updated `Task`.

### `DELETE /tasks/:id`

`204`. Deleting a completed task does not claw back XP or break the streak.

### `POST /tasks/:id/uncomplete`

Tapping a completed row's tile. Reverses the award, decrements any climb it fed, and deletes the
generated post. Returns the same envelope as completion so balances stay in sync. Rejected with
`409 completion_locked` after 24 hours.

---

## Proof & completion

The most consequential flow in the product: it moves XP, coins, streak, climbs and the feed at
once. It is deliberately a single transaction so the celebration screen can render from one
response.

### `POST /tasks/:id/complete`

Send `Idempotency-Key`. For a task with `requiresProof`, upload the photo first (below) and pass
the returned `mediaId`.

**Request**

```jsonc
{
  "completedAt": "2026-08-18T07:12:04Z",  // client clock; server clamps to now if skewed
  "mediaId": "md_71ac",                   // null when proof was skipped
  "caption": "Swam 40 laps before sunrise",
  "audience": "friends"                   // friends | group | everyone
}
```

**200 Response** — everything the celebration screen needs

```jsonc
{
  "task": Task,
  "post": Post | null,            // null when shareToFeed is false
  "awards": {
    "xpEarned": 35,
    "comboMultiplier": 2,
    "coinsEarned": 10,
    "xpTotal": 1875,              // new balances, not deltas
    "coinBalance": 1130,
    "level": 6,
    "leveledUp": false
  },
  "streak": { "current": 13, "best": 31, "extendedToday": true },
  "climb": { "id": "half-marathon", "current": 15, "target": 40,
             "milestoneReached": { "id": "m3", "label": "15k long run" } },
  "badgesEarned": [ Badge ]
}
```

> **Streaks are day-based, in the user's timezone.** Store an IANA zone on the user and compute
> "today" against it. Deriving the day from a UTC timestamp breaks every streak west of Greenwich
> after 00:00 local.

### `POST /media/proof`

`multipart/form-data`, field `file`. Max 12 MB, JPEG/HEIC. Returns
`{ mediaId, url, blurhash, width, height }`. Media not attached to a completion within an hour is
garbage-collected.

Strip EXIF, including GPS, before storing — a proof photo taken at home should not publish a home
address.

---

## Climbs

### `GET /climbs?filter=mine|roped-in|friends`

Backs the three segments on the Climbs tab. `mine` excludes shared climbs; `roped-in` returns only
those with a partner; `friends` returns visible climbs belonging to people you follow, each with
an author and their progress fraction.

### `GET /climbs/:id`

Full `Climb` including milestones, watchers and shared breakdown. `404` if private and not yours.

### `POST /climbs`

```jsonc
{
  "title": "Half marathon in October",
  "measure": "count",
  "target": 40,
  "unit": "training runs",
  "category": "fitness",
  "visibility": "partner",
  "partnerUserId": "u_theo",        // required when visibility is "partner"
  "groupId": "g_morning-club",      // required when visibility is "group"
  "finishBy": "2026-10-12"
}
```

A partner climb creates an invitation, not a fait accompli — the climb exists immediately for the
creator with `shared.theirs = 0`, and the partner gets a `climb_invite` notification. Their
contributions only count once accepted.

A group climb needs no invitation — the creator must already be a member of `groupId`, and every
current member of that group can immediately log sessions against it. New, not yet tested — see
TASKS.md Phase 5.

### `POST /climbs/:id/sessions`

The Log session sheet — progress without a task. Send `Idempotency-Key`.

```json
{ "amount": 1, "note": "legs, badly", "mediaId": null, "loggedAt": "..." }
```

Returns the updated `Climb` plus any `milestoneReached`. Clamp `current` at `target`; never exceed
it.

### `PATCH /climbs/:id`

Edit title, target, unit, visibility, finishBy. Lowering `target` below `current` is
`400 target_below_progress`.

### `POST /climbs/:id/watchers`

Body `{ userIds: [] }`. Watchers are notified when you log — and when you go quiet.
`DELETE /climbs/:id/watchers/:userId` removes one.

---

## Feed & posts

### `GET /feed?scope=friends|groups|everyone`

The three filter pills. Cursor-paginated. The feed is heterogeneous — the client renders three
different cards — so each entry is typed:

```jsonc
{
  "data": [
    { "type": "post",           "post": Post },
    { "type": "completion",     "user": User, "taskTitle": "Submit the grant form",
                                "completedAt": "..." },
    { "type": "group_activity", "group": Group, "headline": "finished 23 tasks before 9am",
                                "thumbnails": [{ "url", "blurhash" }], "overflowCount": 19 }
  ],
  "nextCursor": "..."
}
```

Rank newest-first for launch. Keep the cursor stable against inserts — a keyset cursor on
`(createdAt, id)`, not an offset, or people will see duplicates as the feed moves under them.

### `GET /posts/:id`

Full post with the first page of comments (20) and their first-level replies.

### `POST /posts/:id/like`

`DELETE` the same path to unlike. Both return `{ liked, likeCount }` so the optimistic heart can
reconcile. Liking twice is not an error — it is idempotent by nature.

### `POST /posts/:id/reactions`

Body `{ "key": "flame" }` — the cheer button and the reaction row on the post detail.
`DELETE /posts/:id/reactions/:key` removes one. Returns the full `reactions` array so counts stay
consistent.

### `POST /posts/:id/comments`

Body `{ "body": "...", "parentId": null }`. `parentId` set makes it a reply; replying to a reply
attaches to that reply's parent — the UI has one nesting level only.

`GET` the same path for pagination. `DELETE /comments/:id` for the author or the post owner.

### `DELETE /posts/:id`

Author only. Removes the post but leaves the task completion, XP and streak intact — unsharing is
not undoing.

### `POST /posts/:id/report`

Body `{ reason }`. Required for App Store review of any app with user-generated content. `204`.

---

## Friends & nudges

### `GET /users/:id`

A friend's profile. Adds the relationship context the screen shows:

```jsonc
{
  "user": User,
  "sharedTask": { "id": "t_88", "title": "Gym with Theo" } | null,
  "quietDays": 3,                // days since their last completion
  "streakAtRisk": true,          // gates the "nudge" affordance
  "recentProof": [{ "postId", "url", "blurhash" }]
}
```

`recentProof` is a **preview**, fixed at three thumbnails so the grid has
something to paint while its own first page is in flight. It is not the
gallery — see below.

### `GET /users/:id/posts`

One person's posts, newest first, cursor-paginated. The profile's proof grid
pages through this; without it `recentProof` was the entire reachable set and
a fourth photo could not be asked for.

| Param | | |
|---|---|---|
| `filter` | `proof` \| `all` | `proof` returns only posts that still have a photo. Defaults to `all`. |
| `cursor` | | Opaque keyset cursor from the previous page's `nextCursor`. |
| `limit` | | Defaults to 24, caps at 50. |

Same envelope and same item shape as `GET /feed`, so a tapped tile opens the
post viewer with a real post rather than a thumbnail with no author, likes or
comments on it:

```jsonc
{ "data": [{ "type": "post", "post": Post }], "nextCursor": "eyJ0Ijoi..." | null }
```

`404` for a user who does not exist, is deleted, or is blocked in either
direction — the same answer `GET /users/:id` gives, so the endpoints cannot be
compared to detect a block.

The filter is applied in SQL rather than left to the client. A client that
fetched mixed pages and dropped the text-only rows would get short pages —
sometimes empty ones, with `nextCursor` still set — and an infinite scroll
cannot tell that apart from the end of the list.

Photos past `PROOF_RETENTION_DAYS` have had `photoUrl` nulled by the retention
job, so they leave the `proof` filter on their own and the gallery ends where
the surviving photos do.

### `GET /users/suggested`

Who to follow when the feed is empty, without needing anything typed. Excludes
yourself, anyone you already follow, anyone you have a pending request to, and
anyone blocked in either direction. Ranked newest-member-first until there is a
stronger signal to rank by.

`?limit=` defaults to 20 and caps at 50.

### `GET /users?q=rosa`

Search by name or handle for Find friends. Excludes blocked users and, unless
`discoverableByPhone` is set, users who only match on phone.

### `POST /contacts/match`

Contact sync on the Find friends screen. Send hashed identifiers only — never raw phone numbers or
emails.

```json
{ "phoneHashes": ["sha256:9f2c..."], "emailHashes": ["sha256:1ab8..."] }
```

Returns matched users who have `discoverableByPhone` enabled. Do not persist unmatched hashes.

### `POST /users/:id/follow`

`DELETE` to unfollow. Returns `{ following, followerCount }`. Following a private account creates a
pending request instead — the response carries `"status": "requested"` and the client shows
"Requested".

### `POST /users/:id/nudge`

The nudge sheet.

```json
{ "tone": "kind", "note": "the bar misses you" }
```

`tone: "join"` has a side effect the others don't — it creates a shared task on both users' lists
for tomorrow, and the response includes the created task.

Rate-limit to one nudge per recipient per 24 hours, and reject with `403 nudges_disabled` when
their `friendsCanNudge` is off. This endpoint is a harassment vector if left open.

### `POST /users/:id/block`

Mutual invisibility: removes follows both directions, hides both users from each other's feeds,
search and leaderboards. `DELETE` to unblock.

---

## Groups

### `GET /groups?filter=mine|discover`

Group list with `joined` resolved for the viewer. `?q=` (discover only) matches against name and
description, case-insensitive substring. New param, not yet tested — see TASKS.md Phase 8.

### `POST /groups`

Body `{ name, description?, iconKey? }`. Creates a public group with the caller as its first
member (`role: "owner"`) and returns the `Group`. New endpoint, not yet exercised by a test — see
TASKS.md Phase 8.

### `GET /groups/:id`

Group detail, including this week's goal progress and the member preview. Add `leaderboard` — the
top 5 members by XP this week, same shape as the league.

### `POST /groups/:id/membership`

Join. `DELETE` the same path to leave. Returns `{ joined, memberCount }` — the client currently
increments the count itself, which drifts; the authoritative number in the response fixes that.

### `GET /groups/:id/feed`

Posts from members, same envelope as `/feed`. Members only; `403` otherwise.

---

## Messages

### `GET /conversations`

Inbox list, most-recent first. The header's unread dot is driven by `unreadCount > 0` on any
conversation, so this endpoint must be cheap — keep a denormalised counter rather than counting
messages.

### `GET /conversations/:id/messages`

Reverse-chronological and cursor-paginated (the client reverses for display). Returns the
conversation alongside `data` so a deep link into a thread needs one request.

### `POST /conversations/:id/messages`

Body `{ "type": "text", "text": "..." }`, or share a completion with
`{ "type": "proof", "postId": "p_9f2" }`. Returns the created `Message`.

Accept a client-generated `clientId` and echo it back, so the optimistic bubble can be replaced
rather than duplicated.

### `POST /conversations`

Body `{ userId }` opens or returns the existing direct thread — idempotent, never creates a
duplicate. Body `{ groupId }` does the same for a group's shared thread — new, not yet tested, see
TASKS.md Phase 9. Exactly one of the two fields.

### `POST /conversations/:id/read`

Body `{ upToMessageId }`. Zeroes `unreadCount`. `204`.

---

## Notifications

### `GET /notifications`

Structured, never pre-rendered. The client owns the sentence, the icon and the destination; the
server owns the facts.

```jsonc
{
  "data": [
    {
      "id": "n_41",
      "type": "friend_completed",
      "actors": [ User ],            // [Theo] → "Theo finished..."; 3 → "Theo and 2 others"
      "target": { "type": "post", "id": "p_9f2", "title": "Swam 40 laps" },
      "createdAt": "2026-08-18T07:30:00Z",
      "readAt": null
    }
  ],
  "unreadCount": 4,
  "nextCursor": "..."
}
```

`target.type` is one of `post`, `user`, `group`, `climb`, `badge`, `streak`, `conversation` — that
pair is all the client needs to route the tap.

`message_received` targets the conversation, and its `title` is what the recipient should see at
the top: the group's name for a group thread, the sender's name for a direct one.
`day_not_started` and `tasks_pending` target the user themselves and should route to Today.

Collapse repeats server-side: five likes on one post is one row with five actors, not five rows.

### `POST /notifications/read`

Body `{ ids: [] }`, or `{ all: true }`. Returns the new `unreadCount`.

---

## Streaks, XP & league

### `GET /streak`

Everything on the Your run screen.

```jsonc
{
  "current": 12,
  "best": 31,
  "endsAt": "2026-08-19T00:00:00+01:00",   // local midnight → "ends in 9h"
  "week": [
    { "date": "2026-08-12", "done": true,  "isToday": false },
    { "date": "2026-08-16", "done": false, "isToday": true  }
  ],
  "level": 6,
  "xp": 1840,
  "xpForNextLevel": 2500,
  "coins": 1120,
  "freezesAvailable": 1
}
```

Return all seven days, Monday-first, so the client renders the grid without inventing dates.

### `GET /league`

```jsonc
{
  "name": "Gold III",
  "endsAt": "2026-08-24T23:59:59Z",
  "promoteAbove": 5,           // top 5 go up
  "relegateBelow": 21,         // bottom 5 of 25 go down
  "entries": [
    { "rank": 1, "user": User, "xp": 2210 }
  ]
}
```

The client marks its own row by matching `user.id` against the session — the server does not send
`isYou`.

### `GET /recap/weekly?week=2026-W33`

The Sunday wrap modal.

```jsonc
{
  "weekStart": "2026-08-10", "weekEnd": "2026-08-16",
  "tasksDone": 19, "xpEarned": 740, "leagueRank": 3, "bestDay": "2026-08-12",
  "dailyCounts": [3, 9, 5, 3, 6, 2, 4],   // Mon–Sun, drives the bar chart
  "mostCheered": { "postId": "p_44", "title": "Ran 5k before work",
                   "reactionCount": 22, "photo": { "url", "blurhash" } },
  "isBestWeekEver": true
}
```

---

## Shop & badges

### `GET /shop`

Catalogue plus the viewer's balance and holdings, so the screen renders from one call.

```json
{
  "balance": 1120,
  "items": [
    { "key": "streak-freeze", "name": "Streak freeze",
      "description": "Protects your streak through one missed day",
      "price": 150, "owned": 1, "consumable": true },
    { "key": "gold-frame", "price": 300, "owned": 0, "consumable": false }
  ]
}
```

`owned` is a count for consumables and 0/1 for permanent items — the client disables the button on
a non-consumable already owned.

### `POST /shop/purchase`

Body `{ "key": "streak-freeze" }`. Requires `Idempotency-Key`. Debits atomically — check and
deduct in one transaction or concurrent taps will overdraw.

```json
{ "balance": 970, "item": { "key": "streak-freeze", "owned": 2 } }
```

`402 insufficient_coins` with `{ balance, price }` so the client can say how short you are.

### `GET /badges`

Every badge, earned and not, with progress for the unearned ones ("3 to go").

```json
{
  "badges": [
    { "key": "early-bird", "label": "Early Bird", "earnedAt": "2026-08-15T...",
      "progress": null },
    { "key": "night-owl", "label": "Night Owl", "earnedAt": null,
      "progress": { "current": 7, "target": 10 } }
  ]
}
```

---

## Legal documents

### `GET /legal/:slug` · public

`:slug` is `terms`, `privacy` or `guidelines`. Served from the API rather than bundled so policy
changes don't need an app release.

```json
{
  "slug": "terms",
  "title": "Terms of Service",
  "updatedAt": "2026-08-01",
  "sections": [ { "heading": "1. Using Achivy", "body": "Achivy helps you finish..." } ]
}
```

Plain text bodies, no markup — the client styles them. `Cache-Control` 1 hour.

---

# Delivery

## Realtime & push

Most of the app is fine on pull-to-refresh. Two surfaces are not, and one needs push regardless of
whether the app is open.

### Needs a live channel

- **An open conversation.** Polling a chat thread is visibly bad. A WebSocket at
  `wss://api.achivy.app/v1/ws` authenticated with the access token, subscribing to
  `conversation:<id>`, is enough — message events and typing indicators only.
- **A shared climb being watched.** When a partner logs a session while you have the climb open,
  the bar should move. Channel `climb:<id>`.

### Fine on refresh

Feed, notifications, groups, league and streak all tolerate a fetch on focus. Ship them that way;
add realtime only if the numbers say it's needed.

### Push notifications

Sent via Expo's push service to the token registered at `POST /me/push-token`. Every payload
carries the routing pair so a cold tap lands on the right screen:

```json
{
  "to": "ExponentPushToken[...]",
  "title": "Theo finished a 6am swim",
  "body": "Day 41. You're still in bed.",
  "data": { "type": "friend_completed", "targetType": "post", "targetId": "p_9f2" },
  "badge": 4
}
```

Respect the five notification toggles **server-side** before sending — a user who turned off
`friendActivity` must not receive it, and filtering client-side is too late. Suppress everything
when `pushEnabled` is false.

The streak-at-risk push is the one that risks feeling like nagging. Cap it at one per day, send it
in the user's evening rather than on a UTC schedule, and never send it to someone who already
completed a task that day.

---

## Open decisions

Places where the frontend doesn't imply an answer and the product needs to pick one before the
schema hardens.

1. **How is XP calculated?** The client shows +15 / +35 / +50 for different tasks but never
   decides them. Needs a rule — by category, by estimated effort, or user-chosen from a fixed set.
2. **What earns coins?** The balance is 1,120 with no visible source. Per completion, per streak
   milestone, per league finish?
3. **Does a missed day reset the streak to zero or decrement it?** The Streak freeze item implies a
   hard reset is the default. Confirm, and define whether a freeze is consumed automatically or
   must be armed.
4. **League size and cadence.** The mock shows 5 people; real leagues usually run 20–30 on a weekly
   cycle. Promotion and relegation cutoffs above are a placeholder.
5. **Do private accounts still appear in leagues?** A leaderboard is public by nature and this
   contradicts `privateAccount`.
6. **Shared task semantics.** When one person completes "Gym with Theo", is it done for both, or
   does each complete their own side? The current UI implies one row per person but doesn't settle
   it.
7. **Group creation.** The app browses and joins groups but never creates one. If users should
   create groups, that needs `POST /groups` plus a roles model.
8. **Timezone changes.** If a user flies from Lagos to Berlin mid-streak, does the streak day
   shift? *Recommendation:* pin the zone at signup, let the user change it in Settings, and never
   infer it from the device silently.


### `GET /users/blocked`

People *you* blocked, newest first. Never lists people who blocked you.

### `POST /users/{id}/report`

Body `{ reason }`. `204`. Reports a person for abuse.
