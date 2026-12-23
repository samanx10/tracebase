#!/usr/bin/env bash
# Tracebase and Conduit on one machine, wired together. Local development only.
#
#   deploy/joint/up.sh                         build and start both stacks
#   deploy/joint/up.sh seed <tenant> [grants]  create a Conduit agent for that workspace
#   deploy/joint/up.sh docs <tenant>           load Conduit's sample documents (acme only)
#   deploy/joint/up.sh token <tenant>          mint a one-hour Conduit admin API key
#   deploy/joint/down.sh [-v]                  stop both (-v also deletes their data)
#
# seed, docs and token print JSON on stdout (and nothing else there), so scripts
# and the joint CI workflow can read them.
#
# Needs Docker and a Conduit checkout next to this repo (or CONDUIT_DIR).
# Then: Conduit at http://localhost:3001, Tracebase at http://localhost:3002.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
TRACEBASE=$(cd "$HERE/../.." && pwd)
CONDUIT=${CONDUIT_DIR:-$TRACEBASE/../conduit}
if [ ! -f "$CONDUIT/docker-compose.yml" ]; then
  echo "No Conduit checkout at $CONDUIT. Set CONDUIT_DIR." >&2
  exit 1
fi
CONDUIT=$(cd "$CONDUIT" && pwd)

# Stable dev keys, generated once and kept out of git, so agent tokens and sealed
# secrets survive restarts. Never reuse them anywhere else.
ENV_FILE="$HERE/.joint.env"
if [ ! -f "$ENV_FILE" ]; then
  (
    umask 077
    {
      echo "CONDUIT_AGENT_SIGNING_KEY=$(openssl rand -base64 32)"
      echo "CONDUIT_SECRETS_KEY=$(openssl rand -base64 32)"
      echo "TRACEBASE_SECRETS_KEY=$(openssl rand -base64 32)"
    } > "$ENV_FILE"
  )
fi
set -a
. "$ENV_FILE"
set +a

conduit() { docker compose --project-directory "$CONDUIT" -f "$CONDUIT/docker-compose.yml" "$@"; }
tracebase() { docker compose --project-directory "$TRACEBASE" -f "$TRACEBASE/docker-compose.yml" "$@"; }

wait_for() {
  local name=$1 url=$2
  for _ in $(seq 1 150); do
    if curl -fsS -o /dev/null "$url"; then
      echo "  $name ready"
      return 0
    fi
    sleep 2
  done
  echo "$name did not answer at $url" >&2
  return 1
}

# A workspace id as Conduit shows it (Better Auth organization ids, or acme).
valid_tenant() {
  if ! [[ ${1:-} =~ ^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$ ]]; then
    echo "\"${1:-}\" isn't a Conduit workspace id: copy it from Conduit's Overview (letters, digits, _ and -)." >&2
    exit 2
  fi
}

case "${1:-}" in
  seed)
    tenant=${2:-}
    valid_tenant "$tenant"
    grants=${3:-search_documents,get_passage,lookup_user,reset_password}
    if ! [[ $grants =~ ^[a-z][a-z0-9_]*(,[a-z][a-z0-9_]*)*$ ]]; then
      echo "grants must be tool names separated by commas, such as search_documents,reset_password" >&2
      exit 2
    fi
    # Inside the running gateway, so the seeder uses the gateway's DATABASE_URL (the
    # migrate service has none). It prints the credentials once.
    conduit --profile full exec -T gateway /usr/local/bin/seed-agent \
      -tenant "$tenant" -grants "$grants" -url http://host.docker.internal:8001
    exit 0
    ;;
  docs)
    tenant=${2:-acme}
    valid_tenant "$tenant"
    # Conduit's demo corpus, including the planted INV-5512 invoice; the running
    # ingest worker embeds it within a minute.
    conduit --profile full exec -T -e DATABASE_URL=postgres://conduit:conduit@db:5432/conduit \
      ingest python -m ingest.seed --tenant "$tenant" >&2
    echo '{"tenant":"'"$tenant"'","queued":true}'
    exit 0
    ;;
  token)
    tenant=${2:-}
    valid_tenant "$tenant"
    # A short-lived admin API key for scripts (approving held calls in tests). The
    # command refuses to run without CONDUIT_DEV=1.
    conduit --profile full exec -T -e CONDUIT_DEV=1 gateway /usr/local/bin/mint-dev-token \
      -tenant "$tenant" -name "joint stack"
    exit 0
    ;;
  "") ;;
  *)
    echo "usage: up.sh [seed <tenant> [grants] | docs <tenant> | token <tenant>]" >&2
    exit 2
    ;;
esac

echo "Starting Conduit ($CONDUIT)"
conduit --profile full up -d --build
echo "Starting Tracebase ($TRACEBASE)"
tracebase --profile full up -d --build

wait_for "Conduit gateway" http://localhost:8001/healthz
wait_for "Conduit web" http://localhost:3001/login
wait_for "Tracebase API" http://localhost:8000/healthz
wait_for "Tracebase web" http://localhost:3002/login

cat <<'MSG'

Both products are up.
  Conduit    http://localhost:3001   (gateway http://localhost:8001)
  Tracebase  http://localhost:3002   (API http://localhost:8000)

Sign-up links go to the logs (no mail server here):
  (cd ../conduit && docker compose logs web) | grep -i http
  docker compose logs web | grep -i http

Wire them together (Conduit's docs/TRACEBASE.md):
  1. Conduit: sign up, name a workspace, load the sample documents, then
     Agents > New agent and grant it tools. Copy its connection string.
     Or: deploy/joint/up.sh seed <tenant id from Conduit's Overview>
  2. Tracebase: sign up, then Settings > Conduit and paste the connection string
     (or Conduit's "Open in Tracebase" link fills it in). Test and save.
     Typing it in instead:
       Gateway URL  http://host.docker.internal:8001
       Web URL      http://localhost:3001
     Inside Docker, localhost is the Tracebase server itself, not your machine.
  3. Tracebase: Load the Conduit sample agent, or pick conduit.* tools in a version.
MSG
