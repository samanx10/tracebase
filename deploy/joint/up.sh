#!/usr/bin/env bash
# Tracebase and Conduit on one machine, wired together. Local development only.
#
#   deploy/joint/up.sh                 build and start both stacks
#   deploy/joint/up.sh seed <tenant>   create a Conduit agent for that workspace
#   deploy/joint/down.sh [-v]          stop both (-v also deletes their data)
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

if [ "${1:-}" = "seed" ]; then
  tenant=${2:?usage: up.sh seed <tenant id shown on Conduit Overview>}
  # The gateway image carries the seeder; it prints the credentials once.
  conduit --profile full run --rm --no-deps --entrypoint /usr/local/bin/seed-agent migrate \
    -tenant "$tenant" -url http://host.docker.internal:8001
  exit 0
fi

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
  1. Conduit: sign up, name a workspace, upload documents, then Agents > New agent
     and grant it tools. Copy the client ID and secret (shown once).
     Or: deploy/joint/up.sh seed <tenant id from Conduit's Overview>
  2. Tracebase: sign up, then Settings > Conduit:
       Gateway URL  http://host.docker.internal:8001
       Web URL      http://localhost:3001
     Save, then Test connection.
  3. Tracebase: Load the Conduit sample agent, or pick conduit.* tools in a version.
MSG
