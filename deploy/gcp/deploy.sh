#!/usr/bin/env bash
# Build, migrate, deploy. Run from the repo root on a clean commit:
#   bash deploy/gcp/deploy.sh
# Order matters: the database migrates before the new API starts, and the API is
# deployed before the web app that calls it.
set -euo pipefail
cd "$(dirname "$0")"
source ./config.sh

say() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
gcloud config set project "$PROJECT_ID" >/dev/null

if [[ -n "$(git status --porcelain)" ]]; then
  echo "Uncommitted changes. Commit first, so the image tag matches what's running."; exit 1
fi
TAG=$(git rev-parse --short HEAD)
REG="$REGION-docker.pkg.dev/$PROJECT_ID/$AR_REPO"
CONN=$(gcloud sql instances describe "$SQL_INSTANCE" --format 'value(connectionName)')
NUM=$(gcloud projects describe "$PROJECT_ID" --format 'value(projectNumber)')
# Cloud Run's deterministic URLs: known before the first deploy, so each service can be
# told the other's address up front.
API_URL="https://$API_SERVICE-$NUM.$REGION.run.app"
WEB_URL="${WEB_URL_OVERRIDE:-https://$WEB_SERVICE-$NUM.$REGION.run.app}"

say "Building images $TAG with Cloud Build (no local Docker needed)"
gcloud builds submit ../../api --tag "$REG/api:$TAG"
gcloud builds submit ../../web --tag "$REG/web:$TAG"

say "Migrating the database (Cloud Run job, same image as the API)"
gcloud run jobs deploy "$MIGRATE_JOB" --image "$REG/api:$TAG" --region "$REGION" \
  --service-account "$API_SA@$PROJECT_ID.iam.gserviceaccount.com" \
  --set-cloudsql-instances "$CONN" \
  --set-secrets DATABASE_URL=tracebase-db-url-api:latest \
  --command python --args=-m,app.migrate --max-retries 0 --task-timeout 300
gcloud run jobs execute "$MIGRATE_JOB" --region "$REGION" --wait

say "Deploying the API"
# Models run on users' own keys (BYOK, sealed with tracebase-secrets-key). Vertex AI is
# an optional server-side provider the operator pays for: on only with ENABLE_VERTEX=true.
vertex_env=""
[[ "$ENABLE_VERTEX" == "true" ]] && vertex_env=",GOOGLE_CLOUD_PROJECT=$PROJECT_ID,GOOGLE_CLOUD_LOCATION=global"
# --no-cpu-throttling: the queue worker runs inside the API process (ADR-002) and works
# between requests. With request-based billing Cloud Run throttles CPU outside requests
# and queued runs would stall. Runs survive instance restarts either way (leases).
gcloud run deploy "$API_SERVICE" --image "$REG/api:$TAG" --region "$REGION" \
  --service-account "$API_SA@$PROJECT_ID.iam.gserviceaccount.com" \
  --add-cloudsql-instances "$CONN" \
  --set-secrets DATABASE_URL=tracebase-db-url-api:latest,TRACEBASE_SECRETS_KEY=tracebase-secrets-key:latest \
  --set-env-vars "AUTH_JWKS_URL=$WEB_URL/api/auth/jwks,AUTH_ISSUER=$WEB_URL,CORS_ORIGINS=$WEB_URL,TRACEBASE_WEB_URL=$WEB_URL$vertex_env" \
  --allow-unauthenticated --no-cpu-throttling \
  --min-instances 0 --max-instances 2 --cpu 1 --memory 512Mi --concurrency 40

say "Deploying the web app"
secret_flags="BETTER_AUTH_SECRET=tracebase-better-auth-secret:latest,DATABASE_URL=tracebase-db-url-web:latest"
for pair in GOOGLE_CLIENT_ID:tracebase-google-client-id GOOGLE_CLIENT_SECRET:tracebase-google-client-secret \
            GITHUB_CLIENT_ID:tracebase-github-client-id GITHUB_CLIENT_SECRET:tracebase-github-client-secret \
            RESEND_API_KEY:tracebase-resend-api-key; do
  # Only wire secrets that exist; a provider without its secret just hides its button.
  gcloud secrets describe "${pair##*:}" >/dev/null 2>&1 && secret_flags+=",${pair%%:*}=${pair##*:}:latest"
done
# AUTH_IP_HEADERS: Cloud Run appends the client address to X-Forwarded-For; the web app
# refuses to start on a public https origin without it (per-IP sign-in limits).
env_flags="BETTER_AUTH_URL=$WEB_URL,API_URL=$API_URL,API_PUBLIC_URL=$API_URL,AUTH_IP_HEADERS=x-forwarded-for"
[[ -n "$EMAIL_FROM" ]] && env_flags+=",EMAIL_FROM=$EMAIL_FROM"
[[ -n "$SITE_GITHUB_URL" ]] && env_flags+=",SITE_GITHUB_URL=$SITE_GITHUB_URL"
[[ -n "$SITE_CONTACT" ]] && env_flags+=",SITE_CONTACT=$SITE_CONTACT"
gcloud run deploy "$WEB_SERVICE" --image "$REG/web:$TAG" --region "$REGION" \
  --service-account "$WEB_SA@$PROJECT_ID.iam.gserviceaccount.com" \
  --add-cloudsql-instances "$CONN" \
  --set-secrets "$secret_flags" --set-env-vars "^@^${env_flags//,/@}" \
  --allow-unauthenticated --min-instances 0 --max-instances 3 --cpu 1 --memory 512Mi

say "Smoke test"
curl -fsS "$API_URL/healthz" && echo
curl -fsS -o /dev/null -w "web $WEB_URL -> %{http_code}\n" "$WEB_URL/login"
echo "Live: $WEB_URL  (API: $API_URL, image tag $TAG)"
