# Access, accounts & secrets — free-tier setup

Everything that must exist outside the codebase before the Achivy backend can run, arranged
so the monthly bill is **$0** at low usage. Companion to [`.env.example`](../.env.example).

The goal here is not "cheap". It is **structurally unable to charge you** — no resource that
bills by the hour regardless of traffic. Every remaining service either has a permanent free
allowance or scales to zero.

---

## 1. What costs money, and what we did about it

The original plan billed roughly **$60–80/month at zero users**. Almost none of that was
compute — it was three resources that charge by wall-clock time.

| Component | Original | Monthly | Free-tier replacement |
|---|---|---|---|
| Postgres | Cloud SQL `db-f1-micro` ×2 envs | ~$20 | **Neon** free tier (0.5 GB, scales to zero) |
| Redis | Memorystore + VPC connector | ~$45 | **None** — in-process cache, Postgres idempotency |
| CDN | HTTPS load balancer + Cloud CDN | ~$18 | Public GCS URL, no LB |
| Secrets | 9 Secret Manager secrets | ~$0.60 | **One** secret holding an env blob (6 free versions) |
| Scheduler | 6 jobs | ~$0.30 | **3** tick jobs, app fans out internally |
| Environments | staging + prod projects | 2× everything | One project; `docker compose` is staging |
| Realtime | Always-on WebSockets | quota burn | Polling; WS behind a flag |
| Builds | Cloud Build | free-ish | GitHub Actions (free for public repos) |

**Cloud SQL is the one that matters.** It has no free tier at any size, and it bills for an
idle instance exactly as it bills for a busy one. Everything else on this list is a rounding
error by comparison.

### 1.1 Full inventory

Allowances are per month unless stated. **Verify these at signup** — free tiers change often and
these figures are a snapshot, not a contract.

| Service | Role | Free allowance | Cost beyond it | The catch |
|---|---|---|---|---|
| **Cloud Run** | API + WS | 2M requests · 360k GiB-s · 180k vCPU-s | ~$0.40/M req + compute | Default `max-instances` is **100**. A loop or a scraper is how hobby projects get four-figure bills. Pin it to 2. |
| **Neon** | Postgres | ~0.5 GB · scale-to-zero | ~$19/mo Launch plan | ~1s cold query after idle. Low direct-connection cap — use the pooled host. asyncpg needs `?ssl=require`, not `sslmode`. |
| **Cloud Storage** | avatars, proof | 5 GB · 5k writes · 50k reads | ~$0.02/GB + ops | **US regions only** (`us-central1`/`us-east1`/`us-west1`). Public bucket = anyone with the URL reads it. Cache headers protect the read quota. |
| **Secret Manager** | the env blob | 6 active versions · 10k access ops | $0.06/version/mo | The limit counts **versions**, not secrets. Disable old versions after rotating or they keep counting. |
| **Artifact Registry** | Docker images | 0.5 GB | ~$0.10/GB/mo | A careless Python image is 1 GB by itself. Multi-stage `slim` build + cleanup policy keeping 3. |
| **Cloud Scheduler** | cron | 3 jobs | $0.10/job/mo | 3 jobs per **billing account**, not per project. Hence the hourly/daily/weekly tick dispatch. |
| **Cloud Logging** | logs | 50 GB ingest · 30d retention | ~$0.50/GB | `LOG_LEVEL=DEBUG` in production is the only realistic way to reach 50 GB. Don't. |
| **Workload Identity** | CI auth | free | — | Setup is fiddly, but it beats a JSON key in GitHub secrets. |
| **GitHub Actions** | CI/CD, Playwright | unlimited (public) · 2,000 min (private) | $0.008/min | Playwright plus image builds eat private-repo minutes fast. Public repo removes the ceiling entirely. |
| **Expo Push** | notifications | unlimited, free | — | Needs an APNs key uploaded to EAS → needs Apple Developer for iOS. Enhanced security requires an access token. |
| **Resend** | email | 3,000/mo · 100/day | $20/mo | The 100/day cap. Sending from `resend.dev` works with no domain but lands in spam more often. |
| **Sentry** | errors | 5,000 errors · 1 seat | $26/mo | Performance traces burn the quota far faster than errors do. Keep `TRACES_SAMPLE_RATE=0.0`. |
| **Playwright** | E2E | free | — | Runs inside Actions against `docker compose`, so it costs CI minutes, not cloud spend. |

### 1.2 The actual costs

| Item | Cost | Avoidable? |
|---|---|---|
| **Apple Developer Program** | **$99/yr** | Yes, until you want TestFlight, the App Store, or real iOS push. Expo Go covers development. |
| Domain (`achivy.app`) | ~$15/yr | Yes — `*.run.app` and `storage.googleapis.com` URLs are free and work fine. |
| Google Play | $25 once | Only if you ship Android. |

### 1.3 The five ways this stops being free

Ranked by how likely each is to actually happen:

1. **Forgetting `--max-instances`** on a deploy. The default is 100.
2. **Setting `--min-instances 1`** to dodge cold starts. That's ~$8/mo for an always-warm instance and it voids the whole point.
3. **Enabling WebSockets** without `WS_MAX_SESSION_SECONDS`. One socket open all day is half the monthly vCPU allowance.
4. **A bucket outside a US free-tier region.** Billed from byte one, and moving it later means rewriting every stored URL.
5. **Artifact Registry creeping past 0.5 GB** after a few weeks of deploys with no cleanup policy.

Four of the five are one line in a deploy command or a bucket config. Get them right on day one.

---

## 2. Accounts to sign up for

| Account | Free allowance | Needed for |
|---|---|---|
| **Google Cloud** | Always Free + $300/90-day trial credit | Cloud Run, GCS, Secret Manager, Artifact Registry, Scheduler |
| **Neon** | 0.5 GB storage, scale-to-zero | Postgres |
| **Expo / EAS** | free | push delivery |
| **Resend** | 3,000 emails/mo, 100/day | password reset, weekly recap |
| **GitHub** | 2,000 Actions min/mo (unlimited if public) | CI, deploys, Playwright |
| **Sentry** | 5,000 errors/mo | error tracking |
| **Apple Developer** | **$99/yr — the only unavoidable cost** | APNs key, TestFlight, Sign in with Apple |

You can defer Apple entirely: build with Expo Go on a device and skip real push (`PUSH_ENABLED=false`)
until you actually want the app on the App Store. Nothing in the backend depends on it.

**Skip the domain too.** Cloud Run gives you `https://achivy-api-<hash>-uc.a.run.app` for free, and
media serves from `https://storage.googleapis.com/achivy-media/...`. Buy `achivy.app` when there are
users who'd notice.

---

## 3. Google Cloud — one project

Create **one** project, `achivy`. The staging/prod split was the right call for a team shipping to
users; for a solo fun project it doubles every resource to protect against a risk you don't have.
`docker compose up` is your staging environment.

Set the region to **`us-central1` everywhere**. This is not arbitrary: GCS Always Free storage only
applies in `us-east1`, `us-west1` and `us-central1`. A bucket in `europe-west2` is billed from the
first byte. You'll eat ~100ms extra latency from the UK; at this scale that is invisible.

### 3.1 APIs to enable

```
run.googleapis.com                 storage.googleapis.com
secretmanager.googleapis.com       artifactregistry.googleapis.com
cloudscheduler.googleapis.com      iamcredentials.googleapis.com
sts.googleapis.com                 logging.googleapis.com
```

Note what is *absent*: no `sqladmin`, no `redis`, no `vpcaccess`, no `compute`. Leaving them
disabled means a stray `gcloud` command cannot create a billable resource by accident.

### 3.2 Service accounts

**`achivy-run@achivy.iam.gserviceaccount.com`** — Cloud Run's runtime identity. No key file is
ever downloaded; Cloud Run assumes it directly.

| Role | Scope |
|---|---|
| `roles/secretmanager.secretAccessor` | the one `achivy-env` secret |
| `roles/storage.objectAdmin` | the media bucket only |
| `roles/logging.logWriter` | project |

**`achivy-deployer@achivy.iam.gserviceaccount.com`** — GitHub Actions via **Workload Identity
Federation**, bound to your repo. No JSON key anywhere.

| Role | Why |
|---|---|
| `roles/run.admin` | deploy revisions |
| `roles/artifactregistry.writer` | push images |
| `roles/iam.serviceAccountUser` on `achivy-run` | let Cloud Run run as that SA |

**`achivy-scheduler@achivy.iam.gserviceaccount.com`** — `roles/run.invoker` only.

### 3.3 Cloud Run — the settings that keep it free

Free tier per month: **2M requests, 360k GiB-seconds memory, 180k vCPU-seconds**. Deploy with:

```bash
gcloud run deploy achivy-api \
  --region us-central1 \
  --min-instances 0 \                # never pay for idle — this is the whole game
  --max-instances 2 \                # hard ceiling on a runaway loop or a scraper
  --cpu 1 --memory 512Mi \
  --concurrency 80 \
  --timeout 300 \
  --no-cpu-throttling=false \        # CPU only during requests; always-on CPU voids the free tier
  --set-secrets /secrets/env=achivy-env:latest \
  --service-account achivy-run@achivy.iam.gserviceaccount.com
```

`--min-instances 0` means cold starts of roughly 1–3 seconds for a Python image. That is the price
of free and it is the right trade here. Keep the image slim (`python:3.12-slim`, no build toolchain
in the final layer) and it stays at the low end.

`--max-instances 2` is the single most important line for peace of mind. Cloud Run's default is 100;
one bad loop against an unthrottled endpoint is how people wake up to a four-figure bill.

### 3.4 GCS bucket

```bash
gcloud storage buckets create gs://achivy-media \
  --location us-central1 \
  --uniform-bucket-level-access \
  --public-access-prevention=inherited
```

Make objects publicly readable (`allUsers` → `roles/storage.objectViewer`) so the app serves media
straight from `storage.googleapis.com` with no load balancer. Objects are content-addressed and
therefore immutable, so set `Cache-Control: public, max-age=31536000, immutable` on upload — the
browser and Expo image cache then absorb most reads, which protects the 50k Class B ops/month.

**Lifecycle rules — your auto-delete plan, enforced by the bucket rather than by your code:**

```json
{
  "lifecycle": {
    "rule": [
      { "action": {"type": "Delete"},
        "condition": {"age": 1, "matchesPrefix": ["tmp/"]} },
      { "action": {"type": "Delete"},
        "condition": {"age": 90, "matchesPrefix": ["proof/"]} },
      { "action": {"type": "Delete"},
        "condition": {"age": 365, "matchesPrefix": ["av/"], "numNewerVersions": 1} }
    ]
  }
}
```

`tmp/` is the backstop for the orphan sweep — uploads that never got attached to a completion.
`proof/` at 90 days matches `PROOF_RETENTION_DAYS`; the app should null out `photoUrl` on posts
past that age so the client renders the text-only row instead of a broken image. **Write that
reconciliation job before you enable the rule**, or old posts will show grey boxes.

Also cap ingest: downscale proof photos to 1440px at quality 80 on upload (`PROOF_MAX_EDGE_PX`).
A 12 MB iPhone HEIC becomes ~200 KB, which turns 5 GB from "a few hundred photos" into
"~25,000 photos".

### 3.5 Secret Manager — one secret, not nine

The free tier is **6 active secret versions**. Nine secrets means nine versions on day one, and
every rotation adds more. Instead store the whole env file as one secret:

```bash
gcloud secrets create achivy-env --replication-policy=automatic
gcloud secrets versions add achivy-env --data-file=.env.production
```

Mounted at `/secrets/env` and read at boot. Rotating anything is one new version, and disabling
the old version keeps you at one *active* version. Nine secrets would have cost about $0.60/month —
this is less about the money than about not tripping a quota you forgot existed.

### 3.6 Cloud Scheduler — 3 jobs, 3 free

The free tier is 3 jobs per billing account, and the contract implies six background tasks. So
Scheduler calls one endpoint with a scope and the app fans out:

| Job | Cron | `/internal/jobs/tick?scope=` | Dispatches |
|---|---|---|---|
| `achivy-frequent` | `0,30 * * * *` | `frequent` | morning nudge, mid-morning reminder, streak-at-risk, media sweep, receipts |
| `achivy-daily` | `0 3 * * *` | `daily` | account purge, proof-retention reconcile |
| `achivy-weekly` | `0 4 * * 1` | `weekly` | league rollover, weekly recap |

Authenticate with OIDC as `achivy-scheduler`. The dispatch table lives in code, so adding a seventh
job is a deploy rather than a console visit — which is genuinely nicer than six named jobs anyway.

### 3.7 Artifact Registry

Free storage is **0.5 GB**, and a careless Python image is 1 GB on its own. Use a multi-stage build
on `python:3.12-slim` (target under 250 MB) and set a cleanup policy keeping the 3 most recent
versions. Without the policy you'll silently cross into billing after about a week of deploys.

---

## 4. Postgres — hosted, external, free

You want the MongoDB Atlas shape: a provider outside your cloud account that hands you a
connection URL and never asks for a card. Postgres has several. **Neon** is the closest analogue
and the default here.

| Provider | Free storage | Sleeps? | Notes |
|---|---|---|---|
| **Neon** *(chosen)* | ~0.5 GB | scales to zero, wakes in ~1s | real Postgres, branching, generous compute hours |
| **Supabase** | ~500 MB | **pauses after 7 days idle** | nice dashboard; the pause bites a project you touch weekly |
| **Aiven** | ~5 GB | always on | most storage of the four; **no backups** on the free plan |
| **CockroachDB** | ~10 GB | always on | Postgres *wire* protocol, not Postgres — expect Alembic and extension friction |

Free-tier limits move around; check the current numbers when you sign up rather than trusting this
table. The shape of the trade-off is stable even when the digits aren't.

**Why not Mongo Atlas.** M0 is 512 MB — the same as Neon, so there's no free-tier win. And the
contract is relational at its core: league standings ranked by XP, mutual-follower resolution,
feed fan-out across a follow graph, and `POST /tasks/:id/complete` specified as a single
transaction touching task, post, XP, coins, streak, climb and badges. Modelling that in documents
is work you'd be doing to *avoid* a free database that already exists.

**If Neon's 0.5 GB fills** — move to Aiven's 5 GB, not to Cloud SQL. It's a connection-string
change. The database rows here are tiny; images live in GCS and are what actually grows.

### 4.1 Neon specifics

Free tier: ~0.5 GB storage, one project, scale-to-zero after 5 minutes idle.

Two connection strings, and using the wrong one for the wrong job is the usual first bug:

- **Pooled** (`ep-xxx-pooler...`) → the app. Neon's free tier has a low direct-connection cap and
  Cloud Run will exhaust it otherwise.
- **Direct** (`ep-xxx...`) → Alembic. Migrations need a real session; PgBouncer in transaction mode
  breaks some DDL.

Driver gotcha: **asyncpg does not understand `sslmode`** — it wants `?ssl=require`. psycopg wants
`?sslmode=require`. Same database, two different query strings, and the error message when you mix
them is unhelpful.

Set `DB_POOL_SIZE=3` and `DB_POOL_RECYCLE_SECONDS=300`. After a scale-to-zero the first query takes
roughly a second while the compute wakes; retry once rather than surfacing a 500.

**No `LISTEN`/`NOTIFY`** — it does not survive Neon's compute suspension. That's fine here because
`max-instances 2` and in-process pub/sub cover realtime, but it rules out the obvious "use Postgres
as the message bus" shortcut.

---

## 5. Redis: deliberately absent

With Cloud Run at one or two instances there is nothing to share between processes, so:

| Need | Free-tier home | Why it's actually fine |
|---|---|---|
| Rate limiting | in-process dict + TTL | worst case a user gets 2× the limit across 2 instances |
| Idempotency keys | Postgres table, TTL-swept | must survive restarts anyway — Redis was the weaker choice |
| WS pub/sub | in-process | one instance means no fan-out problem exists |
| Hot counters (unread) | Postgres, denormalised column | the contract already asks for a denormalised counter |

Keep all four behind one interface module. Swapping to Redis later is a config change
(`CACHE_BACKEND=redis`) rather than a refactor — that's the part worth getting right now.

---

## 6. WebSockets: the quota trap

A WebSocket is one long-running HTTP request, and **Cloud Run bills CPU for its entire duration**.
The free tier's 180k vCPU-seconds is about 50 instance-hours per month. A single user holding a
chat socket open for one day consumes ~86k seconds — half your monthly allowance, from one person.

So `REALTIME_MODE=poll` by default. The contract wants realtime on exactly two surfaces:

- **Open conversation** → poll every 4s while the thread is focused. With a handful of users this
  is a few thousand cheap requests a day against a 2M/month allowance.
- **Shared climb being watched** → poll on focus. Nobody is watching a progress bar for hours.

When you do enable WS, `WS_MAX_SESSION_SECONDS=900` forces a reconnect so an idle socket can't pin
an instance overnight, and the client reconnects invisibly.

---

## 7. GitHub Actions

**Make the repo public if you can** — Actions minutes are then unlimited, and private repos get
2,000 minutes/month which Playwright will chew through. There are no secrets in this repo; the only
reason to keep it private is preference.

Repository variables: `GCP_PROJECT_ID`, `GCP_REGION`, `ARTIFACT_REGISTRY_REPO`, `CLOUD_RUN_SERVICE`.

Secrets — three, total:

```
GCP_WORKLOAD_IDENTITY_PROVIDER
GCP_DEPLOY_SERVICE_ACCOUNT
E2E_TEST_USER_PASSWORD
```

Run Playwright against `docker compose` inside the workflow, not against the deployed service. It's
faster, it can't corrupt real data, and it doesn't burn Cloud Run requests.

---

## 8. Billing safety net

Free tiers protect you from steady-state cost, not from a mistake. Add both:

1. **Budget alert** — Billing → Budgets, amount **$1**, alerts at 50% / 90% / 100% to your email.
   At $1 the first alert fires long before anything meaningful accrues.
2. **`--max-instances 2`** on Cloud Run (already above). Budget alerts *notify*; they do not *stop*
   spending. A hard stop requires a Pub/Sub-triggered function that disables billing, which takes
   the app down with it — for a fun project the instance cap plus a $1 alert is the right level of
   paranoia.

Also: the **$300/90-day trial credit** covers experiments. Just don't build habits on it — when it
expires, anything you spun up while it was covering you starts charging.

---

## 9. Local development

Nothing here touches the cloud:

| Service | Image | Port | Stands in for |
|---|---|---|---|
| postgres | `postgres:16-alpine` | 5432 | Neon |
| mailpit | `axllent/mailpit` | 1025 / 8025 | Resend |
| fake-gcs | `fsouza/fake-gcs-server` | 4443 | Cloud Storage |

No Redis container — the in-process backends are what production uses too, so local and deployed
behaviour match. Push has no emulator: keep `PUSH_ENABLED=false` and assert on the payload your push
module *would* have sent.

---

## 10. Provisioning order

Half a day, no credit card charged:

1. Neon project → copy both connection strings.
2. Resend account → API/SMTP credentials, send from `onboarding@resend.dev` (no domain needed).
3. GCP project `achivy`, enable the eight APIs, set region `us-central1`.
4. GCS bucket + public read + lifecycle JSON.
5. Artifact Registry repo + cleanup policy (keep 3).
6. Service accounts and IAM bindings.
7. `achivy-env` secret from your production env file.
8. Workload Identity Federation pool bound to the repo.
9. First deploy, then the 3 Scheduler jobs (they need a URL to invoke).
10. Budget alert at $1.
11. *Later, only when you want a real device build:* Apple Developer, APNs key, Expo access token.

---

## 11. When to undo these choices

Each shortcut has a specific trigger. None of them is "when you feel like it".

| Change back to | When |
|---|---|
| Aiven (5 GB), then Cloud SQL | Neon's 0.5 GB fills; Cloud SQL only when you want PITR you'd genuinely restore from |
| Redis | `max-instances` needs to exceed 2, or rate limits must be exact |
| WebSockets | Users complain chat feels laggy — not before |
| Cloud CDN + domain | Real users outside North America, or GCS egress shows up on a bill |
| Separate staging project | A second person can deploy, or there is data you'd be sad to lose |
| Per-value secrets | More than one service reads them, or someone else needs partial access |

The interfaces are what keeps these cheap to reverse: one cache module, one storage module, one push
module. Get those boundaries right and every row above is a config change.
