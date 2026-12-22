#!/usr/bin/env bash
# Stops the joint stack. -v also deletes both products' volumes (all local data).
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
TRACEBASE=$(cd "$HERE/../.." && pwd)
CONDUIT=$(cd "${CONDUIT_DIR:-$TRACEBASE/../conduit}" && pwd)
docker compose --project-directory "$TRACEBASE" -f "$TRACEBASE/docker-compose.yml" --profile full down "$@"
docker compose --project-directory "$CONDUIT" -f "$CONDUIT/docker-compose.yml" --profile full down "$@"
