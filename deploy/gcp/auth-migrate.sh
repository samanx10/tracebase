#!/usr/bin/env bash
# Creates or updates Better Auth's tables (users, sessions, accounts, jwks) in Cloud SQL.
# Run once after setup.sh, and again whenever the auth config adds fields.
# Needs the Cloud SQL Auth Proxy: https://cloud.google.com/sql/docs/postgres/sql-proxy
set -euo pipefail
cd "$(dirname "$0")"
source ./config.sh
[[ -f .db-password ]] || { echo "No deploy/gcp/.db-password. Run setup.sh first (it writes it)."; exit 1; }
source ./.db-password

CONN=$(gcloud sql instances describe "$SQL_INSTANCE" --project "$PROJECT_ID" --format 'value(connectionName)')
PORT=15499
# The proxy uses your gcloud login (application-default credentials) to open an
# encrypted tunnel to the instance; nothing is exposed to the internet.
cloud-sql-proxy "$CONN" --port "$PORT" &
PROXY=$!
trap 'kill $PROXY 2>/dev/null' EXIT
sleep 4

cd ../../web
DATABASE_URL="postgres://$DB_USER:$DB_PASSWORD@127.0.0.1:$PORT/$DB_NAME" \
BETTER_AUTH_URL="http://migrate.invalid" BETTER_AUTH_SECRET="migrate-only-placeholder-000000000000" \
  pnpm auth:migrate
echo "Better Auth tables are up to date."
