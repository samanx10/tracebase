#!/usr/bin/env bash
# The shared Caddy edge proxy: one per machine, used by Tracebase and Conduit alike.
#
#   deploy/vps/edge.sh install [--email you@example.com]
#       Copies deploy/vps/edge/{compose.yml,Caddyfile} to $EDGE_DIR (default /srv/edge)
#       if they are not there yet, writes $EDGE_DIR/.env (ACME_EMAIL) if missing, creates
#       the `edge` docker network if missing, and starts Caddy. Safe to re-run.
#   deploy/vps/edge.sh site <name> <rendered-file>
#       Installs <rendered-file> as $EDGE_DIR/sites/<name>.caddy and reloads Caddy. A
#       config Caddy rejects is rolled back, so a bad site never takes the others down.
#   deploy/vps/edge.sh reload | status | logs
#
# Existing files in $EDGE_DIR are never overwritten: the other product may own them.
set -euo pipefail
# shellcheck source=deploy/vps/lib.sh
. "$(dirname "$0")/lib.sh"

SRC="$VPS_DIR/edge"

ensure_dir() {
  if [ -d "$1" ] && [ -w "$1" ]; then return; fi
  if mkdir -p "$1" 2>/dev/null && [ -w "$1" ]; then return; fi
  say "creating $1 with sudo (owned by $(id -un))"
  sudo install -d -o "$(id -u)" -g "$(id -g)" "$1"
}

reload() {
  caddy_running || die "Caddy is not running in $EDGE_DIR. Run: deploy/vps/edge.sh install"
  edge_dc exec -T caddy caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile </dev/null
}

install_edge() {
  local email=${ACME_EMAIL:-}
  while [ $# -gt 0 ]; do
    case $1 in
      --email) email=${2:?--email needs an address}; shift 2 ;;
      --email=*) email=${1#*=}; shift ;;
      *) die "unknown option: $1" ;;
    esac
  done
  [ -n "$email" ] || email=$(env_get ACME_EMAIL)

  ensure_dir "$EDGE_DIR"
  ensure_dir "$EDGE_DIR/sites"
  local f
  for f in compose.yml Caddyfile; do
    if [ -e "$EDGE_DIR/$f" ]; then
      cmp -s "$SRC/$f" "$EDGE_DIR/$f" || warn "$EDGE_DIR/$f differs from $SRC/$f; keeping the installed one"
    else
      cp "$SRC/$f" "$EDGE_DIR/$f"
      say "installed $EDGE_DIR/$f"
    fi
  done
  if [ ! -e "$EDGE_DIR/.env" ]; then
    [ -n "$email" ] || die "no ACME email: pass --email you@example.com (Let's Encrypt expiry notices)"
    (umask 077; printf 'ACME_EMAIL=%s\n' "$email" >"$EDGE_DIR/.env")
    say "wrote $EDGE_DIR/.env"
  fi

  if docker network inspect edge >/dev/null 2>&1; then
    say "docker network 'edge' exists"
  else
    docker network create edge >/dev/null
    say "created docker network 'edge'"
  fi

  edge_dc up -d --wait
  say "Caddy is up ($EDGE_DIR). Sites: $(find "$EDGE_DIR/sites" -name '*.caddy' -exec basename {} \; | tr '\n' ' ')"
}

install_site() {
  local name=${1:?usage: edge.sh site <name> <rendered-file>} file=${2:?usage: edge.sh site <name> <rendered-file>}
  [[ $name =~ ^[a-z0-9][a-z0-9-]*$ ]] || die "site name must be lowercase letters, digits and dashes"
  [ -f "$file" ] || die "no such file: $file"
  [ -d "$EDGE_DIR/sites" ] || die "$EDGE_DIR/sites is missing. Run: deploy/vps/edge.sh install"
  caddy_running || die "Caddy is not running in $EDGE_DIR. Run: deploy/vps/edge.sh install"

  local dest="$EDGE_DIR/sites/$name.caddy" backup=""
  if [ -f "$dest" ]; then
    if cmp -s "$file" "$dest"; then
      say "site $name unchanged"
      reload
      return
    fi
    backup=$(mktemp)
    cp "$dest" "$backup"
  fi
  cp "$file" "$dest"
  chmod 644 "$dest"
  if reload; then
    say "site $name installed ($dest)"
    [ -z "$backup" ] || rm -f "$backup"
  else
    if [ -n "$backup" ]; then mv "$backup" "$dest"; else rm -f "$dest"; fi
    reload || true
    die "Caddy rejected the new $name site; the previous config is back in place"
  fi
}

cmd=${1:-}
[ $# -gt 0 ] && shift
require_docker
case $cmd in
  install) install_edge "$@" ;;
  site) install_site "$@" ;;
  reload) reload ;;
  status) edge_dc ps; docker network inspect edge --format '{{range .Containers}}{{.Name}} {{end}}' ;;
  logs) edge_dc logs --tail 200 -f caddy ;;
  *) sed -n '2,13p' "$0"; exit 2 ;;
esac
