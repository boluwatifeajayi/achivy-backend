# Secrets checklist — what to go and collect

A worksheet. Each row is one value to fetch, where to click, and the environment variable it
becomes. Everything here is on a **free tier**; nothing below asks for money.

Companion docs: [`access-and-secrets.md`](./access-and-secrets.md) explains *why* each choice was
made; [`../.env.example`](../.env.example) is the full variable reference.

**Deployment is blocked only by groups A–D.** E and F can wait until there is a device build.

---

## Status — what is live

**Deployed:** https://achivy-api-649643871852.us-central1.run.app

| | Value |
|---|---|
| GCP project | `achivy-prod` (number `649643871852`), owner javeln2026@gmail.com |
| Organisation | `javeln2026-org` (`1072293330071`) |
| Region | `us-central1` |
| Bucket | `achivy-media-prod` — public **get**, no **list** |
| Cloud Run | `achivy-api`, min 0 / max 2, 512Mi, secret mounted at `/secrets/env` |
| Scheduler | `achivy-hourly` / `achivy-daily` / `achivy-weekly`, verified firing |
| Budget | $1 with alerts at 50 / 90 / 100% |
| Neon | 44 tables migrated and seeded |
| Email | **restricted to bolu4good@gmail.com** — see below |

`robotic-haven-382822` under bolu4good@gmail.com is **abandoned**. Its
`achivy-media` and `achivy-media-dev` buckets can be deleted from that account.

### Two things this deploy taught us

**`roles/owner` did not grant GCS access on this org.** Creating the bucket
worked, then `buckets.get` and `buckets.getIamPolicy` were both denied for the
project owner. An explicit `roles/storage.admin` at project level fixed it
instantly. The deploy script now grants it rather than assuming owner is enough.

**`roles/storage.objectViewer` on allUsers leaks a listing.** It includes
`storage.objects.list`, so anyone could enumerate every proof photo in one
request. The bucket uses `roles/storage.legacyObjectReader`, which grants get
without list — verified: object fetch 200, bucket listing 401.

### The email restriction is a domain gate, not an approval queue

Resend refuses every recipient except the account owner until a **domain is
verified** and the `from` address uses that domain. Re-tested after the account
was approved and the refusal is unchanged:

> 550 You can only send testing emails to your own email address
> (bolu4good@gmail.com).

Until that is resolved, `EMAIL_SANDBOX_REDIRECT` routes all mail to
bolu4good@gmail.com so nothing fails silently — but **password reset does not
work for real users**. Three ways out:

1. Buy a domain (~£10/yr), verify it in Resend, set `EMAIL_FROM` to use it. Best long term.
2. Switch to a provider offering *single sender verification*, which verifies one
   address rather than a whole domain, so a personal Gmail can send to anyone.
3. Ship without password reset until a domain exists. Viable only pre-launch.

---

## A · Generate yourself (2 minutes, no account needed)

Run these now and keep the output somewhere safe. Do **not** commit them.

```bash
openssl rand -base64 48   # -> JWT_SECRET_KEY
openssl rand -base64 48   # -> INTERNAL_JOB_TOKEN
openssl rand -base64 24   # -> CONTACT_MATCH_HASH_SALT
```

| ✅ | Value | Variable | Notes |
|---|---|---|---|
| ☐ | Random 48-byte string | `JWT_SECRET_KEY` | Rotating this signs everyone out. Rotate first if anything ever leaks. |
| ☐ | Random 48-byte string | `INTERNAL_JOB_TOKEN` | Fallback auth for the Cloud Scheduler job endpoint. |
| ☐ | Random 24-byte string | `CONTACT_MATCH_HASH_SALT` | **The same value must ship in the mobile app.** Changing it breaks contact matching for every installed build, so pick it once. |

---

## B · Neon — Postgres (free: ~0.5 GB, scales to zero)

<https://neon.tech> → sign up with GitHub → **Create project**.

- Name: `achivy`
- Postgres version: 16 or 17
- Region: pick **US East** (keeps it near Cloud Run in `us-central1`)

Then open **Connection Details**. You need **two different strings** — this trips people up:

| ✅ | Value | Variable | Where |
|---|---|---|---|
| ☐ | Pooled connection string | `DATABASE_URL` | Toggle **Connection pooling ON**. Host contains `-pooler`. |
| ☐ | Direct connection string | `DATABASE_URL_SYNC` | Toggle **Connection pooling OFF**. Host has no `-pooler`. |

Then edit both by hand:

```
DATABASE_URL=postgresql+asyncpg://USER:PASS@ep-xxx-pooler.us-east-2.aws.neon.tech/achivy?ssl=require
DATABASE_URL_SYNC=postgresql+psycopg://USER:PASS@ep-xxx.us-east-2.aws.neon.tech/achivy?sslmode=require
```

Three edits to what Neon gives you, all of them required:

1. `postgresql://` → `postgresql+asyncpg://` (app) and `postgresql+psycopg://` (migrations)
2. asyncpg wants **`?ssl=require`**; it does not understand `sslmode` and the error is unhelpful
3. psycopg wants **`?sslmode=require`**

The app uses the pooled host because Neon's free tier caps direct connections. Alembic needs the
direct one because PgBouncer in transaction mode breaks some DDL.

---

## C · Resend — email (free: 3,000/month, 100/day)

<https://resend.com> → sign up → **API Keys** → **Create API Key** (permission: *Sending access*).

| ✅ | Value | Variable | Notes |
|---|---|---|---|
| ☐ | `re_...` API key | `SMTP_PASSWORD` | Shown **once**. Copy it now. |
| ☐ | literally `resend` | `SMTP_USERNAME` | Not your email — the username is the word `resend`. |
| ☐ | `smtp.resend.com` | `SMTP_HOST` | |
| ☐ | `587` | `SMTP_PORT` | With `SMTP_USE_TLS=true` |
| ☐ | `Achivy <onboarding@resend.dev>` | `EMAIL_FROM` | Works with **no domain purchase**. |

**Skip domain verification for now.** `onboarding@resend.dev` sends fine and costs nothing. When
you buy `achivy.app`, add the domain in Resend and set the SPF/DKIM/DMARC records it gives you —
without those, password-reset mail lands in spam, which reads to users as a broken product.

---

## D · Google Cloud (free: Cloud Run, 5 GB storage, Secret Manager, Scheduler)

<https://console.cloud.google.com> → **New Project** → name it `achivy`. Billing must be enabled
(free tiers still require a card on file; the guardrails in step D6 keep the bill at zero).

Install the CLI once: `brew install --cask google-cloud-sdk`, then `gcloud auth login`.

### D1 · Project and APIs

```bash
gcloud config set project achivy
gcloud services enable \
  run.googleapis.com storage.googleapis.com secretmanager.googleapis.com \
  artifactregistry.googleapis.com cloudscheduler.googleapis.com \
  iamcredentials.googleapis.com sts.googleapis.com logging.googleapis.com
```

| ✅ | Value | Variable |
|---|---|---|
| ☐ | Project ID (e.g. `achivy` or `achivy-472013`) | `GOOGLE_CLOUD_PROJECT` |

Note the **project ID**, not the display name — GCP often appends digits.

### D2 · Storage bucket

**Region matters for the bill.** Always Free storage exists only in `us-east1`, `us-west1` and
`us-central1`. A bucket anywhere else is billed from the first byte.

```bash
gcloud storage buckets create gs://achivy-media \
  --location us-central1 --uniform-bucket-level-access
gcloud storage buckets add-iam-policy-binding gs://achivy-media \
  --member=allUsers --role=roles/storage.objectViewer
```

| ✅ | Value | Variable |
|---|---|---|
| ☐ | `achivy-media` | `GCS_MEDIA_BUCKET` |
| ☐ | `https://storage.googleapis.com/achivy-media` | `MEDIA_CDN_BASE_URL` |
| ☐ | `storage.googleapis.com` | `MEDIA_ALLOWED_HOSTS` |
| ☐ | **leave empty** | `GCS_API_ENDPOINT` |

⚠️ `GCS_API_ENDPOINT` is the local-emulator switch. If it has a value in production, the app talks
to a `fake-gcs-server` that does not exist and every upload fails. It must be blank.

Then add the lifecycle rules (this is your auto-delete plan, enforced by the bucket):

```bash
cat > /tmp/lifecycle.json <<'JSON'
{"lifecycle":{"rule":[
  {"action":{"type":"Delete"},"condition":{"age":1,"matchesPrefix":["tmp/"]}},
  {"action":{"type":"Delete"},"condition":{"age":90,"matchesPrefix":["proof/"]}}
]}}
JSON
gcloud storage buckets update gs://achivy-media --lifecycle-file=/tmp/lifecycle.json
```

### D3 · Artifact Registry (Docker images)

```bash
gcloud artifacts repositories create achivy \
  --repository-format=docker --location=us-central1
```

| ✅ | Value | Variable |
|---|---|---|
| ☐ | `achivy` | `ARTIFACT_REGISTRY_REPO` (GitHub variable) |
| ☐ | `us-central1` | `GCP_REGION` (GitHub variable) |

Free storage is 0.5 GB and our runtime image is 322 MB, so also set a cleanup policy keeping the
3 most recent versions — otherwise you cross into billing after a week of deploys.

### D4 · Service accounts

```bash
# Cloud Run's own identity — no key file is ever downloaded
gcloud iam service-accounts create achivy-run --display-name="Achivy Cloud Run"
gcloud iam service-accounts create achivy-deployer --display-name="Achivy GitHub deployer"
gcloud iam service-accounts create achivy-scheduler --display-name="Achivy Scheduler"
```

| ✅ | Value | Used as |
|---|---|---|
| ☐ | `achivy-run@PROJECT.iam.gserviceaccount.com` | Cloud Run runtime identity |
| ☐ | `achivy-deployer@PROJECT.iam.gserviceaccount.com` | `GCP_DEPLOY_SERVICE_ACCOUNT` (GitHub secret) |
| ☐ | `achivy-scheduler@PROJECT.iam.gserviceaccount.com` | `INTERNAL_JOB_SERVICE_ACCOUNT` |

Roles are listed in [`access-and-secrets.md` §3.2](./access-and-secrets.md). I can run the binding
commands when we get to deployment — they are long and easy to mistype.

### D5 · Workload Identity Federation (GitHub → GCP, no JSON keys)

This is the fiddliest part and the one worth not rushing. It lets GitHub Actions authenticate to
GCP without a downloadable key that could leak. I'll walk through it at deployment time.

| ✅ | Value | Variable |
|---|---|---|
| ☐ | `projects/N/locations/global/workloadIdentityPools/github/providers/achivy` | `GCP_WORKLOAD_IDENTITY_PROVIDER` (GitHub secret) |

### D6 · Budget alert — do this one first, honestly

Billing → **Budgets & alerts** → **Create budget**:

- Amount: **$1**
- Alert thresholds: 50%, 90%, 100% → your email

At $1 the first alert fires long before anything meaningful accrues. Budget alerts *notify*, they
do not *stop* spending — the hard guard is `--max-instances 2` on the Cloud Run deploy, which is
already in the pipeline.

---

## E · Sentry — error tracking (free: 5,000 errors/month) · optional

<https://sentry.io> → new project → platform **Python / FastAPI**.

| ✅ | Value | Variable |
|---|---|---|
| ☐ | `https://xxx@yyy.ingest.sentry.io/zzz` | `SENTRY_DSN` |

Leave `SENTRY_TRACES_SAMPLE_RATE=0.0`. Performance traces burn that quota far faster than errors do.

---

## F · Deferred — only when you want the app on a real device

Nothing in the backend needs these to deploy. The API runs, and push stays inert
(`PUSH_BACKEND=console`) until they exist.

| ✅ | Value | Variable | From |
|---|---|---|---|
| ☐ | Apple Developer Program — **$99/yr, the only real cost** | — | <https://developer.apple.com> |
| ☐ | Bundle ID, e.g. `app.achivy.mobile` | `APPLE_BUNDLE_ID` | Certificates → Identifiers |
| ☐ | Team ID | `APPLE_TEAM_ID` | Membership page |
| ☐ | APNs Auth Key `.p8` | *(uploaded to Expo, not to us)* | Certificates → Keys. **Downloadable once.** |
| ☐ | Expo access token | `EXPO_ACCESS_TOKEN` | expo.dev → Account settings → Access tokens |
| ☐ | Google OAuth iOS client ID | `GOOGLE_OAUTH_IOS_CLIENT_ID` | GCP → APIs & Services → Credentials |
| ☐ | Google OAuth Android client ID | `GOOGLE_OAUTH_ANDROID_CLIENT_ID` | same |
| ☐ | Google OAuth Web client ID | `GOOGLE_OAUTH_WEB_CLIENT_ID` | same |

Worth knowing: Apple and Google sign-in need **no client secret**. The app does the native flow and
the backend verifies the token against the provider's public keys, so only the public IDs above are
stored.

Also: **Apple returns the user's name only on first authorisation.** The code already persists it
on that first request — lose it there and it is gone permanently.

---

## Paste them here when you have them

Fill this in and send it to me (or drop it in `.env.production`, which is gitignored). This whole
block becomes the single `achivy-env` secret in Secret Manager.

```bash
# --- app ---
APP_ENV=production
API_BASE_URL=https://          # the *.run.app URL, filled in after the first deploy
LOG_FORMAT=json
LOG_LEVEL=INFO
ENABLE_API_DOCS=false
CORS_ALLOWED_ORIGINS=

# --- A: generated ---
JWT_SECRET_KEY=
INTERNAL_JOB_TOKEN=
CONTACT_MATCH_HASH_SALT=

# --- B: Neon ---
DATABASE_URL=
DATABASE_URL_SYNC=

# --- C: Resend ---
SMTP_HOST=smtp.resend.com
SMTP_PORT=587
SMTP_USERNAME=resend
SMTP_PASSWORD=
SMTP_USE_TLS=true
EMAIL_FROM=Achivy <onboarding@resend.dev>

# --- D: Google Cloud ---
GOOGLE_CLOUD_PROJECT=
GCS_MEDIA_BUCKET=achivy-media
GCS_API_ENDPOINT=
MEDIA_CDN_BASE_URL=https://storage.googleapis.com/achivy-media
MEDIA_ALLOWED_HOSTS=storage.googleapis.com
INTERNAL_JOB_SERVICE_ACCOUNT=

# --- E: Sentry (optional) ---
SENTRY_DSN=
SENTRY_ENVIRONMENT=production
SENTRY_TRACES_SAMPLE_RATE=0.0

# --- push stays off until F ---
PUSH_ENABLED=false
PUSH_BACKEND=console
```

---

## Order to do it in

1. **D6 budget alert** — sixty seconds, and it means nothing else can surprise you
2. **A generated secrets** — no account needed
3. **B Neon** — five minutes, unblocks everything
4. **C Resend** — five minutes
5. **D1–D4 GCP** — twenty minutes with the CLI
6. **D5 Workload Identity** — leave for deployment day, we do it together
7. **E, F** — whenever
