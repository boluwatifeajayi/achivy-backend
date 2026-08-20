#!/usr/bin/env bash
# First deploy to Cloud Run, and every deploy after it.
#
# Idempotent: every step either creates a thing or notices it already exists,
# so re-running is safe and is the normal way to ship a change.
#
#   gcloud auth login && gcloud config set project robotic-haven-382822
#   ./scripts/deploy.sh
set -euo pipefail

PROJECT=achivy-prod
REGION=us-central1
SERVICE=achivy-api
REPO=achivy
BUCKET=achivy-media-prod
SECRET=achivy-env
ENV_FILE=.env.production

RUN_SA="achivy-run@${PROJECT}.iam.gserviceaccount.com"
DEPLOY_SA="achivy-deployer@${PROJECT}.iam.gserviceaccount.com"
SCHED_SA="achivy-scheduler@${PROJECT}.iam.gserviceaccount.com"
IMAGE="${REGION}-docker.pkg.dev/${PROJECT}/${REPO}/${SERVICE}"

step() { printf '\n\033[1m== %s\033[0m\n' "$1"; }
have() { [ -n "${1:-}" ]; }

[ -f "$ENV_FILE" ] || { echo "missing $ENV_FILE"; exit 1; }
gcloud auth list --filter=status:ACTIVE --format='value(account)' | grep -q . \
  || { echo "not authenticated. run: gcloud auth login"; exit 1; }
gcloud config set project "$PROJECT" --quiet

step "APIs"
# Absent on purpose: sqladmin, redis and vpcaccess. Leaving them disabled means
# a stray command cannot create a resource that bills by the hour.
gcloud services enable \
  run.googleapis.com storage.googleapis.com secretmanager.googleapis.com \
  artifactregistry.googleapis.com cloudscheduler.googleapis.com \
  iamcredentials.googleapis.com sts.googleapis.com logging.googleapis.com \
  --quiet

step "Artifact Registry"
gcloud artifacts repositories describe "$REPO" --location="$REGION" --quiet >/dev/null 2>&1 || \
  gcloud artifacts repositories create "$REPO" \
    --repository-format=docker --location="$REGION" \
    --description="Achivy container images" --quiet
# Free storage is 0.5GB and one image is ~324MB, so without pruning this is
# the first thing that starts costing money — every deploy adds a version.
# Written to a real file: the earlier version passed the policy via process
# substitution, which failed silently and left the repository unpruned until it
# had reached 1GB.
cat > /tmp/achivy-cleanup.json <<'JSON'
[
  {
    "name": "keep-recent",
    "action": {"type": "Keep"},
    "mostRecentVersions": {"keepCount": 3}
  },
  {
    "name": "delete-older-than-30d",
    "action": {"type": "Delete"},
    "condition": {"olderThan": "30d"}
  }
]
JSON
gcloud artifacts repositories set-cleanup-policies "$REPO" --location="$REGION" \
  --policy=/tmp/achivy-cleanup.json --quiet >/dev/null
echo "  cleanup policy: keep 3 versions, delete anything over 30 days"

step "Service accounts"
for pair in "achivy-run:Cloud Run runtime" "achivy-deployer:GitHub deployer" "achivy-scheduler:Cloud Scheduler"; do
  name="${pair%%:*}"; desc="${pair#*:}"
  gcloud iam service-accounts describe "${name}@${PROJECT}.iam.gserviceaccount.com" --quiet >/dev/null 2>&1 || \
    gcloud iam service-accounts create "$name" --display-name="Achivy ${desc}" --quiet
done

step "IAM"
# roles/owner did not grant GCS access on this org: creating the bucket worked,
# then buckets.get and buckets.getIamPolicy were both denied. An explicit
# storage.admin at project level fixed it immediately, so it is granted here
# rather than assumed.
ADMIN=$(gcloud config get-value account)
gcloud projects add-iam-policy-binding "$PROJECT" \
  --member="user:${ADMIN}" --role="roles/storage.admin" --quiet >/dev/null 2>&1 || true
# The runtime account gets the narrowest set that still works: read its own
# secret, write its own bucket, write logs. No project-wide storage or secret
# access, so the next service deployed here inherits nothing.
gcloud projects add-iam-policy-binding "$PROJECT" \
  --member="serviceAccount:${RUN_SA}" --role="roles/logging.logWriter" --quiet >/dev/null
gcloud storage buckets add-iam-policy-binding "gs://${BUCKET}" \
  --member="serviceAccount:${RUN_SA}" --role="roles/storage.objectAdmin" --quiet >/dev/null

step "Secret"
gcloud secrets describe "$SECRET" --quiet >/dev/null 2>&1 || \
  gcloud secrets create "$SECRET" --replication-policy=automatic --quiet
gcloud secrets versions add "$SECRET" --data-file="$ENV_FILE" --quiet >/dev/null
gcloud secrets add-iam-policy-binding "$SECRET" \
  --member="serviceAccount:${RUN_SA}" --role="roles/secretmanager.secretAccessor" --quiet >/dev/null
# The free tier counts ACTIVE versions, not secrets, so retire the old ones.
for v in $(gcloud secrets versions list "$SECRET" --filter="state:enabled" \
           --format="value(name)" --sort-by=~name | tail -n +2); do
  gcloud secrets versions disable "$v" --secret="$SECRET" --quiet >/dev/null || true
done
echo "  active versions: $(gcloud secrets versions list "$SECRET" --filter='state:enabled' --format='value(name)' | wc -l | tr -d ' ')"

step "Bucket public read"
# roles/storage.objectViewer includes storage.objects.list, so granting it to
# allUsers lets anyone enumerate every object in the bucket. Content-addressed
# paths are unguessable, but a listing hands them over. legacyObjectReader is
# the role that grants get WITHOUT list, which is what serving media actually
# needs.
gcloud storage buckets remove-iam-policy-binding "gs://${BUCKET}" \
  --member=allUsers --role=roles/storage.objectViewer --quiet >/dev/null 2>&1 || true
gcloud storage buckets add-iam-policy-binding "gs://${BUCKET}" \
  --member=allUsers --role=roles/storage.legacyObjectReader --quiet >/dev/null
echo "  allUsers can read objects, not list them"

step "Bucket lifecycle"
# The bucket deletes proof photos a short while AFTER the app stops showing
# them. Derived from the same setting so the two cannot drift apart: a bucket
# that deletes first leaves posts pointing at missing objects.
RETENTION=$(grep '^PROOF_RETENTION_DAYS=' "$ENV_FILE" | cut -d= -f2)
RETENTION=${RETENTION:-60}
LIFECYCLE_GRACE_DAYS=2
DELETE_AT=$((RETENTION + LIFECYCLE_GRACE_DAYS))
cat > /tmp/achivy-lifecycle.json <<JSON
{"lifecycle":{"rule":[
  {"action":{"type":"Delete"},"condition":{"age":1,"matchesPrefix":["tmp/"]}},
  {"action":{"type":"Delete"},"condition":{"age":${DELETE_AT},"matchesPrefix":["proof/"]}}
]}}
JSON
gcloud storage buckets update "gs://${BUCKET}" --lifecycle-file=/tmp/achivy-lifecycle.json --quiet
echo "  app hides proof photos at ${RETENTION}d, bucket deletes at ${DELETE_AT}d"

step "Migrations"
# Run before the new image serves traffic, against the DIRECT Neon host:
# PgBouncer in transaction mode breaks some DDL.
SYNC_URL=$(grep '^DATABASE_URL_SYNC=' "$ENV_FILE" | cut -d= -f2-)
docker run --rm -e "DATABASE_URL_SYNC=${SYNC_URL}" \
  "$(docker build -q --target runtime .)" alembic upgrade head

step "Build and push"
gcloud auth configure-docker "${REGION}-docker.pkg.dev" --quiet
TAG="$(git rev-parse --short HEAD)"
docker build --target runtime --platform linux/amd64 -t "${IMAGE}:${TAG}" -t "${IMAGE}:latest" .
docker push "${IMAGE}:${TAG}"
docker push "${IMAGE}:latest"

step "Deploy"
# --max-instances 2 is the cost guard: the default is 100, and one runaway
# loop against an unthrottled endpoint is how a hobby project gets a bill.
# --min-instances 0 means cold starts, which is the price of paying nothing.
gcloud run deploy "$SERVICE" \
  --image="${IMAGE}:${TAG}" \
  --region="$REGION" \
  --platform=managed \
  --service-account="$RUN_SA" \
  --set-secrets="/secrets/env=${SECRET}:latest" \
  --min-instances=0 \
  --max-instances=2 \
  --cpu=1 \
  --memory=512Mi \
  --concurrency=80 \
  --timeout=300 \
  --allow-unauthenticated \
  --quiet

URL=$(gcloud run services describe "$SERVICE" --region="$REGION" --format='value(status.url)')

step "Point the app at its own URL"
if grep -q 'REPLACE-AFTER-FIRST-DEPLOY' "$ENV_FILE"; then
  sed -i '' "s|https://REPLACE-AFTER-FIRST-DEPLOY.run.app|${URL}|" "$ENV_FILE"
  gcloud secrets versions add "$SECRET" --data-file="$ENV_FILE" --quiet >/dev/null
  # A :latest secret is resolved when a revision is CREATED, not on every
  # read, so a new secret version needs a new revision or the old values keep
  # serving. A label change is enough to force one.
  gcloud run services update "$SERVICE" --region="$REGION" \
    --update-labels="secret-rev=$(date +%s)" --quiet >/dev/null
  echo "  API_BASE_URL set to ${URL}"
fi

step "Scheduler"
gcloud projects add-iam-policy-binding "$PROJECT" \
  --member="serviceAccount:${SCHED_SA}" --role="roles/run.invoker" --quiet >/dev/null
JOB_TOKEN=$(grep '^INTERNAL_JOB_TOKEN=' "$ENV_FILE" | cut -d= -f2-)
# Three jobs, because three is what the free tier allows. Each scope fans out
# to several jobs inside the app.
create_job() {
  local name="$1" schedule="$2" scope="$3"
  gcloud scheduler jobs describe "$name" --location="$REGION" --quiet >/dev/null 2>&1 && \
    gcloud scheduler jobs delete "$name" --location="$REGION" --quiet >/dev/null
  gcloud scheduler jobs create http "$name" \
    --location="$REGION" --schedule="$schedule" --time-zone=UTC \
    --uri="${URL}/v1/internal/jobs/tick?scope=${scope}" \
    --http-method=POST \
    --oidc-service-account-email="$SCHED_SA" \
    --headers="X-Internal-Token=${JOB_TOKEN}" \
    --attempt-deadline=300s --quiet
}
create_job achivy-frequent "0,30 * * * *" frequent
create_job achivy-daily  "0 3 * * *"  daily
create_job achivy-weekly "0 4 * * 1"  weekly

step "Smoke test"
sleep 5
code=$(curl -s -o /tmp/achivy-health.json -w '%{http_code}' "${URL}/health")
cat /tmp/achivy-health.json; echo
[ "$code" = "200" ] || { echo "health check returned ${code}"; exit 1; }
curl -s -o /dev/null -w 'legal docs: HTTP %{http_code}\n' "${URL}/v1/legal/terms"

printf '\n\033[1mDeployed:\033[0m %s\n' "$URL"
