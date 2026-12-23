#!/usr/bin/env bash
# Writes deploy/vps/.env from .env.example with fresh secrets (mode 600).
#
#   deploy/vps/init-env.sh                                   asks for the hosts and email
#   deploy/vps/init-env.sh --web-host tracebase.example.com --api-host api.tracebase.example.com \
#       --email you@example.com [--set KEY=VALUE ...] [--force]
#
# Generates POSTGRES_PASSWORD, BETTER_AUTH_SECRET and TRACEBASE_SECRETS_KEY. Refuses to
# replace an existing .env unless --force; with --force the old file is kept as
# .env.bak-<time>, because new secrets make stored model keys unreadable.
set -euo pipefail
# shellcheck source=deploy/vps/lib.sh
. "$(dirname "$0")/lib.sh"

usage() { sed -n '2,10p' "$0"; exit "${1:-0}"; }

web_host="" api_host="" email="" force=false
sets=()
while [ $# -gt 0 ]; do
  case $1 in
    --web-host) web_host=${2:?}; shift 2 ;;
    --web-host=*) web_host=${1#*=}; shift ;;
    --api-host) api_host=${2:?}; shift 2 ;;
    --api-host=*) api_host=${1#*=}; shift ;;
    --email) email=${2:?}; shift 2 ;;
    --email=*) email=${1#*=}; shift ;;
    --set) sets+=("${2:?}"); shift 2 ;;
    --set=*) sets+=("${1#*=}"); shift ;;
    --force) force=true; shift ;;
    -h|--help) usage ;;
    *) printf 'unknown option: %s\n' "$1" >&2; usage 2 ;;
  esac
done

if [ -e "$ENV_FILE" ] && ! $force; then
  die "$ENV_FILE already exists. It holds the secrets key your stored data depends on; pass --force to replace it (the old one is kept as a backup)."
fi

ask() { # ask VAR "Question" [default]
  local answer
  if [ ! -t 0 ]; then die "missing --${1//_/-} (no terminal to ask on)"; fi
  read -r -p "$2${3:+ [$3]}: " answer
  printf -v "$1" '%s' "${answer:-${3:-}}"
}

[ -n "$web_host" ] || ask web_host "Web host (e.g. tracebase.example.com)"
[ -n "$api_host" ] || ask api_host "API host" "api.$web_host"
[ -n "$email" ] || ask email "Email for Let's Encrypt notices"

host_re='^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$'
for h in "$web_host" "$api_host"; do
  [[ $h =~ $host_re ]] || die "not a hostname: '$h' (lowercase, no scheme, no path)"
done
[ "$web_host" != "$api_host" ] || die "the web and API hosts must differ"
[[ $email =~ ^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$ ]] || die "not an email address: '$email'"

# Secrets from the kernel's CSPRNG; no openssl needed.
rand_b64() { head -c "$1" /dev/urandom | base64 | tr -d '\n'; }
rand_hex() { od -An -tx1 -N "$1" /dev/urandom | tr -d ' \n'; }

# KEY=VALUE pairs to write; a later --set wins. Plain arrays: macOS ships bash 3.2.
keys=() vals=()
put() {
  local i
  for i in "${!keys[@]}"; do
    if [ "${keys[$i]}" = "$1" ]; then vals[i]=$2; return; fi
  done
  keys+=("$1"); vals+=("$2")
}
lookup() { # lookup KEY: index of KEY in keys, or nothing
  local i
  for i in "${!keys[@]}"; do [ "${keys[$i]}" != "$1" ] || { printf '%s' "$i"; return; }; done
}
put TRACEBASE_WEB_HOST "$web_host"
put TRACEBASE_API_HOST "$api_host"
put ACME_EMAIL "$email"
put POSTGRES_PASSWORD "$(rand_hex 24)"
put BETTER_AUTH_SECRET "$(rand_b64 32)"
put TRACEBASE_SECRETS_KEY "$(rand_b64 32)"
for kv in ${sets[@]+"${sets[@]}"}; do
  [[ $kv =~ ^[A-Z][A-Z0-9_]*=.*$ ]] || die "--set wants KEY=VALUE, got '$kv'"
  put "${kv%%=*}" "${kv#*=}"
done

tmp=$(mktemp "$VPS_DIR/.env.XXXXXX")
trap 'rm -f "$tmp"' EXIT
chmod 600 "$tmp"
written=" "
while IFS= read -r line || [ -n "$line" ]; do
  i=""
  if [[ $line =~ ^([A-Z][A-Z0-9_]*)= ]]; then i=$(lookup "${BASH_REMATCH[1]}"); fi
  if [ -n "$i" ]; then
    printf '%s=%s\n' "${keys[$i]}" "${vals[$i]}"
    written="$written${keys[$i]} "
  else
    printf '%s\n' "$line"
  fi
done <"$VPS_DIR/.env.example" >"$tmp"
for i in "${!keys[@]}"; do
  case $written in *" ${keys[$i]} "*) ;; *) printf '%s=%s\n' "${keys[$i]}" "${vals[$i]}" >>"$tmp" ;; esac
done

if [ -e "$ENV_FILE" ]; then
  backup="$ENV_FILE.bak-$(date +%Y%m%d-%H%M%S)"
  cp -p "$ENV_FILE" "$backup"
  chmod 600 "$backup"
  warn "kept the previous file as $backup"
fi
mv "$tmp" "$ENV_FILE"
trap - EXIT
chmod 600 "$ENV_FILE"

say "wrote $ENV_FILE (mode 600)"
cat <<EOF

  Web  https://$web_host
  API  https://$api_host

Next:
  1. Copy $ENV_FILE somewhere safe and offline (a password manager). Losing
     TRACEBASE_SECRETS_KEY loses every stored model key.
  2. Set RESEND_API_KEY and EMAIL_FROM in it, or email sign-up stays off (docs/VPS.md, "Email").
  3. deploy/vps/deploy.sh
EOF
