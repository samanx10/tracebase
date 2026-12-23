# Shared helpers for the deploy/vps scripts. Sourced, not run.
# shellcheck shell=bash

VPS_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# shellcheck disable=SC2034  # used by the scripts that source this file
REPO_DIR=$(cd "$VPS_DIR/../.." && pwd)
ENV_FILE="$VPS_DIR/.env"
# Where the shared Caddy stack lives on the host (deploy/vps/edge.sh install).
EDGE_DIR=${EDGE_DIR:-/srv/edge}
# The compose project. Override only to run a second copy on one machine (tests).
PROJECT=${COMPOSE_PROJECT_NAME:-tracebase}

say() { printf '==> %s\n' "$*"; }
warn() { printf 'warning: %s\n' "$*" >&2; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

# env_get KEY: the value of KEY in .env (last assignment wins), without surrounding quotes.
# .env is read as data, never sourced, so a value can't run code.
env_get() {
  [ -f "$ENV_FILE" ] || return 0
  local line value
  line=$(grep -E "^[[:space:]]*$1=" "$ENV_FILE" | tail -n 1) || true
  value=${line#*=}
  value=${value%$'\r'}
  case $value in
    \"*\") value=${value#\"}; value=${value%\"} ;;
    \'*\') value=${value#\'}; value=${value%\'} ;;
  esac
  printf '%s' "$value"
}

require_env_file() {
  [ -f "$ENV_FILE" ] || die "$ENV_FILE is missing. Run deploy/vps/init-env.sh first."
}

# dc ARGS...: docker compose for this stack, with the optional local override file.
dc() {
  local files=(-f "$VPS_DIR/compose.yml")
  [ -f "$VPS_DIR/compose.override.yml" ] && files+=(-f "$VPS_DIR/compose.override.yml")
  docker compose -p "$PROJECT" --project-directory "$VPS_DIR" --env-file "$ENV_FILE" "${files[@]}" "$@"
}

# edge_dc ARGS...: docker compose for the shared Caddy stack. Always project "edge", even
# when COMPOSE_PROJECT_NAME is set for this stack.
edge_dc() { docker compose -p edge --project-directory "$EDGE_DIR" -f "$EDGE_DIR/compose.yml" "$@"; }

caddy_running() {
  [ -f "$EDGE_DIR/compose.yml" ] && [ -n "$(edge_dc ps --status running -q caddy 2>/dev/null)" ]
}

require_docker() {
  command -v docker >/dev/null 2>&1 || die "docker is not installed (docs/VPS.md, step 4)."
  docker compose version >/dev/null 2>&1 || die "the docker compose plugin is missing (docs/VPS.md, step 4)."
  docker info >/dev/null 2>&1 || die "cannot talk to the Docker daemon (is your user in the docker group?)."
}
