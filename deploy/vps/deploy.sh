#!/usr/bin/env bash
# Deploy (or redeploy) Tracebase on this machine. Idempotent: run it after every change.
#
#   deploy/vps/deploy.sh                 pull images (default), migrate, start, install the site
#   deploy/vps/deploy.sh --build         build the images here from this checkout instead
#   IMAGE_TAG=v1.2.0 deploy/vps/deploy.sh   deploy (or roll back to) a given release
#   deploy/vps/deploy.sh --no-site       skip the Caddy site (stack only)
#
# Steps: check .env, make sure the shared Caddy edge runs, pull or build, `up --wait`
# (db healthy, both migrations complete, api /readyz and web healthy), render
# tracebase.caddy.tmpl and install it in Caddy, check both hosts over https, print URLs.
set -euo pipefail
# shellcheck source=deploy/vps/lib.sh
. "$(dirname "$0")/lib.sh"

mode=pull site=true
while [ $# -gt 0 ]; do
  case $1 in
    --build) mode=build; shift ;;
    --pull) mode=pull; shift ;;
    --no-site) site=false; shift ;;
    -h|--help) sed -n '2,11p' "$0"; exit 0 ;;
    *) die "unknown option: $1 (see --help)" ;;
  esac
done

require_docker
require_env_file

# --- 1. Check the configuration --------------------------------------------------------
perm=$(stat -c %a "$ENV_FILE" 2>/dev/null || stat -f %Lp "$ENV_FILE")
if [ "$perm" != 600 ]; then
  chmod 600 "$ENV_FILE"
  warn "$ENV_FILE was mode $perm; set it to 600"
fi

web_host=$(env_get TRACEBASE_WEB_HOST)
api_host=$(env_get TRACEBASE_API_HOST)
for key in TRACEBASE_WEB_HOST TRACEBASE_API_HOST POSTGRES_PASSWORD BETTER_AUTH_SECRET TRACEBASE_SECRETS_KEY; do
  [ -n "$(env_get "$key")" ] || die "$key is empty in $ENV_FILE (deploy/vps/init-env.sh generates it)"
done
case "$web_host $api_host" in
  *example.com*) die "TRACEBASE_WEB_HOST / TRACEBASE_API_HOST are still the example hosts" ;;
esac
local_only=false
case $web_host in *.localhost) local_only=true ;; esac

if [ "$(env_get EMAIL_LOG_LINKS)" = true ] && ! $local_only; then
  die "EMAIL_LOG_LINKS=true on a public host would let anyone sign up as any address (the link lands in a log, not the inbox). Set RESEND_API_KEY and EMAIL_FROM instead (docs/VPS.md, Email)."
fi
if [ -z "$(env_get RESEND_API_KEY)" ] || [ -z "$(env_get EMAIL_FROM)" ]; then
  $local_only || warn "RESEND_API_KEY / EMAIL_FROM are empty: email sign-up and password reset will fail until they are set (demo and OAuth still work)"
fi
# The shell's value wins over .env, as it does for compose itself.
profiles=${COMPOSE_PROFILES-$(env_get COMPOSE_PROFILES)}
embedded=${API_WORKER_ENABLED-$(env_get API_WORKER_ENABLED)}
separate_worker=false
case ",$profiles," in *,worker,*) separate_worker=true ;; esac
if $separate_worker && [ "$embedded" != false ]; then
  warn "the worker profile is on and API_WORKER_ENABLED isn't false: two workers will share the queue (safe, but probably not what you meant)"
fi
if ! $separate_worker && [ "$embedded" = false ]; then
  die "API_WORKER_ENABLED=false without COMPOSE_PROFILES=worker would leave no worker: runs would stay queued"
fi

# --- 2. The shared edge proxy ----------------------------------------------------------
if $site; then
  if ! docker network inspect edge >/dev/null 2>&1 || ! caddy_running; then
    say "the edge proxy isn't running; installing it in $EDGE_DIR"
    "$VPS_DIR/edge.sh" install --email "$(env_get ACME_EMAIL)"
  fi
else
  docker network inspect edge >/dev/null 2>&1 || docker network create edge >/dev/null
fi

# --- 3. Images ---------------------------------------------------------------------------
tag=${IMAGE_TAG:-$(env_get IMAGE_TAG)}
tag=${tag:-latest}
if [ $mode = build ]; then
  say "building images ($tag) from $REPO_DIR"
  dc build migrate auth-migrate tracebase-web
else
  say "pulling images ($tag)"
  dc pull --quiet || die "pull failed. Private registry? docker login ghcr.io (docs/VPS.md, step 8). Or build here: deploy/vps/deploy.sh --build"
fi

# --- 4. Migrate and start ----------------------------------------------------------------
# depends_on runs db -> migrate + auth-migrate -> web -> api; --wait returns once every
# long-running service is healthy (api: /readyz) and fails if a migration fails.
# Back from a separate worker to the embedded one: --remove-orphans keeps services of an
# inactive profile, so stop that container explicitly.
$separate_worker || dc rm -sf tracebase-worker >/dev/null 2>&1 || true

say "starting the stack (migrations run first)"
if ! dc up -d --wait --wait-timeout 300 --remove-orphans --no-build; then
  dc ps -a >&2 || true
  dc logs --tail 60 migrate auth-migrate tracebase-api tracebase-web >&2 || true
  die "the stack did not become healthy (logs above). The previous containers of a failed service were replaced; see docs/VPS.md, Rollback."
fi

# --- 5. Caddy site -----------------------------------------------------------------------
if $site; then
  rendered=$(mktemp)
  trap 'rm -f "$rendered"' EXIT
  sed -e "s/__TRACEBASE_WEB_HOST__/$web_host/g" -e "s/__TRACEBASE_API_HOST__/$api_host/g" \
    "$VPS_DIR/tracebase.caddy.tmpl" >"$rendered"
  "$VPS_DIR/edge.sh" site tracebase "$rendered"

  # --- 6. Check both hosts through Caddy (first certificates can take a minute) ---------
  port=${EDGE_HTTPS_PORT:-443}
  curl_tls=()
  $local_only && curl_tls=(-k)   # Caddy's internal CA signs *.localhost
  check() { curl -fsS -o /dev/null ${curl_tls[@]+"${curl_tls[@]}"} --max-time 10 --resolve "$1:$port:127.0.0.1" "https://$1:$port$2"; }
  ok=false
  for _ in $(seq 1 30); do
    if check "$web_host" /login && check "$api_host" /readyz; then ok=true; break; fi
    sleep 3
  done
  if $ok; then
    say "https checks passed: $web_host/login and $api_host/readyz"
  else
    warn "https checks through Caddy failed. DNS not pointing here yet, or the certificate is still being issued: deploy/vps/edge.sh logs"
  fi
fi

# --- 7. Record and report ----------------------------------------------------------------
api_image=$(dc images -q tracebase-api 2>/dev/null | head -n 1)
printf '%s tag=%s mode=%s api=%s\n' "$(date -u +%FT%TZ)" "$tag" "$mode" "${api_image:-?}" >>"$VPS_DIR/.deploy-history"

suffix=""
[ "${EDGE_HTTPS_PORT:-443}" = 443 ] || suffix=":$EDGE_HTTPS_PORT"
cat <<EOF

Tracebase is up (project $PROJECT, images $tag).
  Web  https://$web_host$suffix
  API  https://$api_host$suffix   (/readyz)

  Status   docker compose -p $PROJECT -f deploy/vps/compose.yml ps
  Logs     docker compose -p $PROJECT -f deploy/vps/compose.yml logs -f tracebase-api tracebase-web
  History  deploy/vps/.deploy-history   (roll back: IMAGE_TAG=<tag> deploy/vps/deploy.sh)
EOF
