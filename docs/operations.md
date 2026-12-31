# Operations

What is running, how to change it, and what to do when it breaks.

**Live:** https://achivy-api-649643871852.us-central1.run.app

---

## The estate

| Thing | Where | Notes |
|---|---|---|
| API | Cloud Run `achivy-api`, us-central1 | min 0 / max 2, 512Mi, 1 vCPU |
| Database | Neon `neondb`, AWS us-east-2 | pooled for the app, direct for Alembic |
| Media | GCS `achivy-media-prod` | public **get**, no **list** |
| Config | Secret Manager `achivy-env` | mounted at `/secrets/env` |
| Jobs | Cloud Scheduler ×3 | every 30m / daily 03:00 / Monday 04:00, all UTC |
| Images | Artifact Registry `achivy` | keeps the 3 most recent |
| Email | Gmail SMTP as javeln2026@gmail.com | ~500 recipients/day on a free account |
| Budget | $1, alerts at 50 / 90 / 100% | notifies, does not stop spending |

GCP project `achivy-prod` (`649643871852`) in org `javeln2026-org`, owned by
javeln2026@gmail.com.

---

## Deploying

**Push to `main`.** CI runs the tests, builds the image, and only then deploys.
Nothing else is needed.

```
push to main
  ├─ test    ruff, format, migrations up+down, 352 tests, coverage ≥70%
  ├─ image   build the runtime target, fail if over 400MB
  └─ deploy  migrate Neon → build → push → deploy → smoke test
                                                  └─ roll back if unhealthy
```

GitHub authenticates with **Workload Identity Federation** — a short-lived OIDC
token, no JSON key anywhere — and the provider is conditioned on this one
repository, so no other repo can mint credentials for it.

`./scripts/deploy.sh` does the same thing from a laptop, and is also what
creates any missing infrastructure. Both are idempotent.

### Changing configuration

```bash
vim .env.production
make secret
```

`make secret` publishes the file, retires the previous version, and forces a
new revision. That last part is not optional and is easy to miss by hand: a
`:latest` secret is resolved **when a revision is created**, not on every read,
so adding a version changes nothing until a new revision exists. This bit me
twice in one session — once when switching to Gmail, once when adding the
Google client IDs — and both times the old config kept serving while the
console showed the new version.

A `:latest` secret is resolved **when a revision is created**, not on every
read. Adding a version changes nothing on its own — the old values keep serving
until a new revision exists. `deploy.sh` forces one; by hand you must too.

Old versions get disabled after each deploy because the free tier counts
**active versions**, not secrets.

### Rolling back

```bash
gcloud run revisions list --service=achivy-api --region=us-central1
gcloud run services update-traffic achivy-api --region=us-central1 \
  --to-revisions=achivy-api-00002-bdp=100
```

CI does this automatically when the post-deploy health check fails. It does not
roll back the database: a migration that needs undoing is a manual
`alembic downgrade`.

---

## Looking at the data

```bash
make db        # http://localhost:8081
make db-stop
```

pgweb against the local database: browse tables, filter rows, run queries. It
sits behind a compose profile, so a plain `docker compose up` does not start
it, and this file never leaves a laptop.

**For production, use Neon's own console** rather than pointing this at it.
console.neon.tech has a table browser and SQL editor already, with the
connection scoped to the account rather than a URL sitting in a container. If
you ever do need pgweb against production, run it with `--readonly` — one
mistyped DELETE in a GUI has no undo.

```bash
make psql      # a shell instead, against the local database
```

---

## Checking the whole thing works

```bash
SMOKE_EMAIL=... SMOKE_PASSWORD=... make prod-smoke
```

Both belong to the test account the checks sign in with.

166 assertions against the deployed service: two accounts, every main feature,
then the edges — wrong owners, replays, oversized and mistyped uploads,
malformed cursors, injection-shaped search strings, rate limits, blocking,
refresh-token reuse. Nothing there should ever return 500; the point of the
edge half is that misuse produces a clean error instead of a stack trace.

It is safe to re-run: it reuses the bolu account if it exists and creates a
fresh throwaway friend each time. Those pile up, so clear them afterwards:

```bash
docker compose run --rm api python scripts/clean_production.py          # dry run
docker compose run --rm api python scripts/clean_production.py --apply
```

That keeps the accounts in KEEP_HANDLES, the three editorial groups, the shop
catalogue and the legal documents, and removes everything else — including the
progress the tests generated on the real account, because leaving it would be
inventing a history that never happened. It prints the storage paths it orphans;
remove those with `gcloud storage rm`, since the container has no Google
credentials.

It has already earned its keep twice. It found a 500 on saving a re-uploaded
avatar (duplicate content-addressed media rows), and a window where a
just-issued signup token was rejected because the commit was queued behind the
welcome email's SMTP call. Neither was reachable from the unit suite, which
overrides the session dependency and never sends real mail.

---

## Checking on it

```bash
curl https://achivy-api-649643871852.us-central1.run.app/health
curl 'https://achivy-api-649643871852.us-central1.run.app/health?deep=true'
```

The default check is deliberately shallow. `?deep=true` also probes the bucket,
which is a Class B operation — at one uptime check a minute that would spend
most of the 50k monthly free allowance on health checks alone.

```bash
# recent errors
gcloud logging read 'resource.type="cloud_run_revision" AND severity>=ERROR' \
  --limit=20 --freshness=1h

# what a job run did
gcloud logging read 'resource.type="cloud_run_revision" AND jsonPayload.message=~"job tick"' \
  --limit=5 --freshness=24h

# every email the service has sent
gcloud logging read 'resource.type="cloud_run_revision" AND jsonPayload.message=~"email sent"' \
  --limit=20 --freshness=24h
```

Run a job by hand:

```bash
gcloud scheduler jobs run achivy-frequent --location=us-central1
```

`gcloud scheduler jobs describe` reports `status.code: -1` even for successful
runs. Check the Cloud Run logs for a request from `Google-Cloud-Scheduler`
instead — that is the honest signal.

---

## Push notifications

Built and tested, delivered nowhere: `PUSH_BACKEND=console` records payloads
and makes no network call. It stays that way until there is a device build.

| Sent for | Gated by | Buzzes |
|---|---|---|
| Reactions, comments | `commentsAndReactions` | once per post per day |
| A friend completing something | `friendActivity` | once per post per day |
| New follower, climb invite, partner logged | `friendActivity` | once per day |
| Nudges | `nudges` | once per day |
| Badges | always | once |
| Streak at risk | always | once, in the user's evening |
| **Nothing planned today** | always | once, at 9am local |
| **List set but not started** | always | once, 10:30–11:30 local |
| **Direct and group messages** | always | see below |

Everything except messages buzzes at most once per collapse bucket — a fifth
like on the same post must not be a fifth interruption.

Chat is the exception, because a day-long bucket is too quiet for it: two
messages eight hours apart are two things you want to know about. The rule
instead is the one a person would expect — **if you are caught up, the next
message buzzes; if you are already sitting on unread messages you have been
told, so the rest land silently until you read them.** A burst of five is one
interruption; reading the thread re-arms it.

Messages and badges have no toggle of their own, so `pushEnabled` is the only
way to silence them. A dedicated "direct messages" setting is the obvious next
addition if that turns out to be too blunt.

Two separate morning prompts, and they are mutually exclusive by design:

- **9am** — nothing on the list at all. Never for an account quiet for a month,
  because a daily push into an abandoned inbox is spam.
- **10:30** — a list was set and nothing has been ticked off. Anyone already
  underway is skipped: telling someone who has started that they have work left
  is the fastest way to get notifications turned off.

Nobody gets both in one morning. The 10:30 job ignores an empty list, which is
the 9am job's business.

The scheduled tick runs **every 30 minutes**, not hourly, because 10:30 is
unreachable on the hour and some timezones are offset by 45 minutes. Each pass
picks up whoever it is currently that time for, and every job is idempotent per
day, so running twice an hour costs reachability and nothing else.

### The copy rotates

The same sentence every morning stops being read within a week, so each type
has several phrasings and rotates between them — seeded on the recipient and
the date. Two people get different wording on the same morning; one person gets
different wording on consecutive mornings.

Deterministic, not random: the same notification re-rendered produces the same
words, so a retry cannot arrive worded differently from the attempt it is
retrying. Variants live in `app/modules/notifications/copy.py`, and a test
asserts none of them can reach a phone with an unfilled `{placeholder}`.

---

## Alerting

| | |
|---|---|
| Uptime check | `/health` every 5 minutes from Oregon and Ireland |
| Alert: unreachable | uptime failing for 5 minutes |
| Alert: 5xx | more than 3 server errors in 5 minutes |
| Goes to | javeln2026@gmail.com |
| Budget | $1, at 50 / 90 / 100% |

The uptime check deliberately hits the shallow `/health`, not `?deep=true`: a
bucket probe every five minutes would spend a meaningful slice of the 50k
monthly free Class B operations on monitoring.

---

## Costs

Everything sits inside a free allowance. The five ways that stops being true,
in the order they are likely to happen:

1. **Losing `--max-instances 2`.** The Cloud Run default is 100.
2. **Setting `--min-instances 1`** to avoid cold starts. About $8/month, and it
   defeats the entire arrangement.
3. **Turning on WebSockets** without `WS_MAX_SESSION_SECONDS`. Cloud Run bills
   CPU for a request's whole duration, and one socket held open all day is
   roughly half the monthly vCPU allowance.
4. **A bucket outside us-central1 / us-east1 / us-west1.** Billed from the
   first byte, and moving it later means rewriting stored URLs.
5. **Artifact Registry past 0.5GB.** The cleanup policy keeps 3 versions.

Cold start is 1.5–2s, warm requests ~0.35s. That is the price of `min 0`.

### Checking the bill without waiting for it

Cost data lags by a day or more, so measure usage against the allowances
instead:

```bash
# container images — the one that actually overran
gcloud artifacts repositories describe achivy --location=us-central1 \
  --format='value(sizeBytes)'

# bucket
gcloud storage du gs://achivy-media-prod --summarize

# active secret versions (6 free), scheduler jobs (3 free)
gcloud secrets versions list achivy-env --filter='state:enabled'
gcloud scheduler jobs list --location=us-central1
```

Artifact Registry is the one to watch, and it is not obvious why: every deploy
adds an image version, one image is ~324MB, and the free allowance is 512MB.
Two deploys fill it. It reached 1GB before anyone looked, because the cleanup
policy in the deploy script had been passed via process substitution and failed
silently — the command reported nothing and the repository was never pruned.
The policy now comes from a real file, keeps 3 versions, and deletes anything
over 30 days.

`sizeBytes` is a cached metric and lags deletions by hours. Count the images to
see the current truth:

```bash
gcloud artifacts docker images list \
  us-central1-docker.pkg.dev/achivy-prod/achivy/achivy-api --format='value(version)' | wc -l
```

Cloud Scheduler sits at 3 of 3 free jobs. A fourth costs $0.10/month, which is
the reason the app fans out from three ticks rather than registering a job per
task.

---

## Images

Uploads are capped, stripped of EXIF, downscaled and re-encoded before storage.

| | Proof | Avatar |
|---|---|---|
| Accepted | JPEG · PNG · HEIC, ≤12MB | ≤8MB |
| Stored | long edge 1440, q80 | 512 square, plus a 128 thumbnail |
| Typical | a 12MP photo lands at 25–65KB | ~4KB |
| Time | ~120ms | ~70ms |
| Retention | **60 days**, then the photo disappears | kept while it is the avatar |

### How proof photos expire

Two months, enforced in two places and deliberately in this order:

| Day | What happens |
|---|---|
| 60 | The daily job clears `photoUrl` and `photoBlurhash`. The post survives — caption, XP, likes, streak byline — it just renders as the text-only completion row. |
| 62 | The bucket lifecycle rule deletes the object. |

The gap matters. GCS applies a lifecycle rule asynchronously and may act up to a
day after the condition is met, so if both used day 60 a sweep could delete the
file while posts still pointed at it, and the feed would show broken images.
Clearing the reference first means the worst case is a photo that is already
hidden lingering in storage for two more days.

`deploy.sh` derives the bucket age from `PROOF_RETENTION_DAYS + 2`, so changing
the retention in one place moves both. Changing only the env var, without
redeploying, would leave the bucket on its old schedule.

Avatars have no expiry: an avatar is current until it is replaced, and each
upload is content-addressed so replacing one writes a new object.

That timing is worth protecting. Two things make it fast and both are easy to
undo by accident:

- **`draft()`** lets libjpeg decode a 12MP JPEG straight to roughly the size we
  need, instead of materialising it in full.
- **Stripping EXIF with `paste`** into a fresh canvas is a C-level blit.
  Doing the same with `putdata(list(getdata()))` builds a list of a million
  Python tuples and costs 397ms on its own — more than everything else
  combined. That was the original implementation; removing it took a 12MP photo
  from 1.26s to 0.12s.

`make bench` re-measures. Processing runs in a worker thread, so a large upload
does not stall other requests: `/health` stays at ~7ms while a 12MP photo is
being processed.

**The remaining wait is the network, not the server.** Uploading an unmodified
8MB photo over mobile data dwarfs 120ms of processing. The fix for that is on
the client: resize to ~1600px before uploading (Expo's `ImageManipulator`).
The server will still cap and re-encode, so nothing downstream changes.

---

## Known limits

**Email is a personal Gmail.** Around 500 recipients a day, and the From
address must stay javeln2026@gmail.com. Fine for now; a verified domain is the
upgrade, and it improves deliverability at the same time.

**Rate limits and idempotency are in-process.** Correct at one or two
instances. Past that they need Redis — the interfaces are already in place, so
it is a config change rather than a rewrite.

**No self-serve account restore.** Deletion schedules a purge 30 days out and
the email says to reply, which lands in javeln2026@gmail.com. Recovery is
manual until an endpoint exists.

**`roles/owner` does not grant GCS access in this org.** Creating a bucket
works, then `buckets.get` is denied. `roles/storage.admin` at project level is
granted explicitly for this reason; do not assume owner is enough.
