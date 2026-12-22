#!/usr/bin/env bash
# One-time setup of a Google Cloud project for Tracebase. Safe to re-run: every step
# checks before it creates. See docs/DEPLOYMENT.md for what each step does and why.
#
#   gcloud auth login && gcloud auth application-default login
#   bash deploy/gcp/setup.sh
set -euo pipefail
cd "$(dirname "$0")"
source ./config.sh

say() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
exists() { "$@" >/dev/null 2>&1; }

say "Project $PROJECT_ID, region $REGION"
gcloud config set project "$PROJECT_ID" >/dev/null
BILLING=$(gcloud billing projects describe "$PROJECT_ID" --format='value(billingAccountName)')
if [[ -z "$BILLING" ]]; then
  echo "This project has no billing account linked. Link one in the console first:"
  echo "  https://console.cloud.google.com/billing/linkedaccount?project=$PROJECT_ID"
  exit 1
fi

say "Enabling APIs (takes a minute the first time)"
gcloud services enable \
  run.googleapis.com sqladmin.googleapis.com artifactregistry.googleapis.com \
  cloudbuild.googleapis.com secretmanager.googleapis.com aiplatform.googleapis.com \
  billingbudgets.googleapis.com iam.googleapis.com

say "Artifact Registry repository: $AR_REPO"
exists gcloud artifacts repositories describe "$AR_REPO" --location "$REGION" ||
  gcloud artifacts repositories create "$AR_REPO" --repository-format docker \
    --location "$REGION" --description "Tracebase images"

say "Cloud SQL instance: $SQL_INSTANCE ($SQL_TIER). Creating one takes ~10 minutes."
exists gcloud sql instances describe "$SQL_INSTANCE" ||
  gcloud sql instances create "$SQL_INSTANCE" --database-version POSTGRES_17 \
    --edition ENTERPRISE --tier "$SQL_TIER" --region "$REGION" \
    --storage-size 10 --storage-auto-increase --backup-start-time 03:00
exists gcloud sql databases describe "$DB_NAME" --instance "$SQL_INSTANCE" ||
  gcloud sql databases create "$DB_NAME" --instance "$SQL_INSTANCE"

CONN=$(gcloud sql instances describe "$SQL_INSTANCE" --format 'value(connectionName)')

put_secret() { # name value: creates the secret or adds a new version; never prints the value
  local name=$1 value=$2
  if exists gcloud secrets describe "$name"; then
    printf '%s' "$value" | gcloud secrets versions add "$name" --data-file=- >/dev/null
  else
    printf '%s' "$value" | gcloud secrets create "$name" --data-file=- --replication-policy automatic >/dev/null
  fi
  echo "  secret $name set"
}

say "Database user and connection-string secrets"
if exists gcloud secrets describe tracebase-db-url-api; then
  echo "  already set (delete the tracebase-db-url-* secrets to rotate the password)"
else
  DB_PASSWORD=$(openssl rand -base64 30 | tr -d '/+=' | head -c 32)
  if exists gcloud sql users describe "$DB_USER" --instance "$SQL_INSTANCE"; then
    gcloud sql users set-password "$DB_USER" --instance "$SQL_INSTANCE" --password "$DB_PASSWORD"
  else
    gcloud sql users create "$DB_USER" --instance "$SQL_INSTANCE" --password "$DB_PASSWORD"
  fi
  # Cloud Run reaches Cloud SQL over a unix socket at /cloudsql/<connection name>.
  # psycopg (API) and node-postgres (web) spell the socket path slightly differently.
  put_secret tracebase-db-url-api "postgresql://$DB_USER:$DB_PASSWORD@/$DB_NAME?host=/cloudsql/$CONN"
  put_secret tracebase-db-url-web "postgres://$DB_USER:$DB_PASSWORD@localhost/$DB_NAME?host=/cloudsql/$CONN"
  # Local copy for auth-migrate.sh (through the Cloud SQL proxy). Gitignored, chmod 600.
  umask 077
  printf 'DB_PASSWORD=%s\n' "$DB_PASSWORD" > .db-password
  unset DB_PASSWORD
fi

say "Better Auth secret"
exists gcloud secrets describe tracebase-better-auth-secret ||
  put_secret tracebase-better-auth-secret "$(openssl rand -base64 32)"

say "BYOK secrets key (seals users' model keys; rotating it makes stored keys unreadable)"
exists gcloud secrets describe tracebase-secrets-key ||
  put_secret tracebase-secrets-key "$(openssl rand -base64 32)"

say "Optional secrets (OAuth, email). Press Enter to skip any; re-run setup.sh to add later."
for pair in GOOGLE_CLIENT_ID:tracebase-google-client-id GOOGLE_CLIENT_SECRET:tracebase-google-client-secret \
            GITHUB_CLIENT_ID:tracebase-github-client-id GITHUB_CLIENT_SECRET:tracebase-github-client-secret \
            RESEND_API_KEY:tracebase-resend-api-key; do
  var=${pair%%:*}; name=${pair##*:}
  if exists gcloud secrets describe "$name"; then echo "  $name already set"; continue; fi
  read -r -s -p "  $var (Enter to skip): " value; echo
  [[ -n "$value" ]] && put_secret "$name" "$value"
done

say "Service accounts (least privilege: each service gets only what it uses)"
for sa in "$API_SA" "$WEB_SA"; do
  exists gcloud iam service-accounts describe "$sa@$PROJECT_ID.iam.gserviceaccount.com" ||
    gcloud iam service-accounts create "$sa" --display-name "$sa (Cloud Run)"
done
API_SA_EMAIL="$API_SA@$PROJECT_ID.iam.gserviceaccount.com"
WEB_SA_EMAIL="$WEB_SA@$PROJECT_ID.iam.gserviceaccount.com"
grant_project() { gcloud projects add-iam-policy-binding "$PROJECT_ID" --member "serviceAccount:$1" --role "$2" --condition None >/dev/null; echo "  $2 -> $1"; }
grant_project "$API_SA_EMAIL" roles/cloudsql.client
# Only used when deploy.sh runs with ENABLE_VERTEX=true (operator-paid Gemini on Vertex AI).
grant_project "$API_SA_EMAIL" roles/aiplatform.user
grant_project "$WEB_SA_EMAIL" roles/cloudsql.client
grant_secret() { exists gcloud secrets describe "$2" && gcloud secrets add-iam-policy-binding "$2" --member "serviceAccount:$1" --role roles/secretmanager.secretAccessor >/dev/null && echo "  read $2 -> $1" || true; }
grant_secret "$API_SA_EMAIL" tracebase-db-url-api
grant_secret "$API_SA_EMAIL" tracebase-secrets-key
for s in tracebase-db-url-web tracebase-better-auth-secret tracebase-google-client-id tracebase-google-client-secret \
         tracebase-github-client-id tracebase-github-client-secret tracebase-resend-api-key; do
  grant_secret "$WEB_SA_EMAIL" "$s"
done

say "Budget alert: \$$BUDGET_USD/month"
if gcloud billing budgets list --billing-account "${BILLING#billingAccounts/}" --format 'value(displayName)' | grep -qx "tracebase-$PROJECT_ID"; then
  echo "  already exists"
else
  gcloud billing budgets create --billing-account "${BILLING#billingAccounts/}" \
    --display-name "tracebase-$PROJECT_ID" --budget-amount "${BUDGET_USD}USD" \
    --filter-projects "projects/$PROJECT_ID" \
    --threshold-rule percent=0.5 --threshold-rule percent=0.9 --threshold-rule percent=1.0
fi

say "Done. Next: bash deploy/gcp/auth-migrate.sh, then bash deploy/gcp/deploy.sh"
