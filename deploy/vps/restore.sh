#!/usr/bin/env bash
# Replace the Tracebase database with a backup from deploy/vps/backup.sh.
#
#   deploy/vps/restore.sh /srv/backups/tracebase/tracebase-20270101T031500Z.dump [--yes]
#   deploy/vps/restore.sh latest [--yes]       the newest dump in BACKUP_DIR
#
# Stops the API, worker and web app, takes a safety dump of the current database,
# restores the file into a scratch database and swaps it in, then starts the stack again
# so migrations bring an older dump up to the running images' schema. Use the .env that
# was live when the dump was made: its TRACEBASE_SECRETS_KEY unseals the stored keys.
set -euo pipefail
# shellcheck source=deploy/vps/lib.sh
. "$(dirname "$0")/lib.sh"

file="" yes=false
for arg in "$@"; do
  case $arg in
    --yes|-y) yes=true ;;
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    *) file=$arg ;;
  esac
done
[ -n "$file" ] || die "usage: deploy/vps/restore.sh <dump-file|latest> [--yes]"

require_env_file
require_docker
dir=${BACKUP_DIR:-$(env_get BACKUP_DIR)}
dir=${dir:-/srv/backups/tracebase}
if [ "$file" = latest ]; then
  file=$(find "$dir" -maxdepth 1 -name 'tracebase-*.dump' | sort -r | head -n 1)
  [ -n "$file" ] || die "no backups in $dir"
fi
[ -f "$file" ] || die "no such file: $file"
[ -n "$(dc ps --status running -q db)" ] || dc up -d --wait db
dc exec -T db pg_restore --list >/dev/null <"$file" || die "$file is not a readable pg_dump archive"

if ! $yes; then
  [ -t 0 ] || die "pass --yes to restore without a prompt"
  printf 'This replaces the Tracebase database with %s.\nType "restore" to continue: ' "$file"
  read -r answer
  [ "$answer" = restore ] || die "cancelled"
fi

say "stopping api, worker and web"
for svc in tracebase-api tracebase-worker tracebase-web; do dc stop "$svc" >/dev/null 2>&1 || true; done

umask 077
mkdir -p "$dir"
safety="$dir/pre-restore-$(date -u +%Y%m%dT%H%M%SZ).dump"
say "safety dump of the current database: $safety"
dc exec -T db pg_dump -U tracebase -d tracebase --format=custom --no-owner </dev/null >"$safety"

say "recreating the database"
dc exec -T db dropdb -U tracebase --if-exists --force tracebase_restore </dev/null >/dev/null
dc exec -T db createdb -U tracebase -O tracebase tracebase_restore </dev/null
# Restore into a scratch database first, so a failed restore leaves the live one intact.
if ! dc exec -T db pg_restore -U tracebase -d tracebase_restore --no-owner --exit-on-error <"$file"; then
  dc exec -T db dropdb -U tracebase --if-exists tracebase_restore </dev/null || true
  dc start tracebase-web tracebase-api >/dev/null 2>&1 || true
  die "pg_restore failed; the current database is untouched"
fi
dc exec -T db psql -U tracebase -d postgres -v ON_ERROR_STOP=1 -q \
  -c "DROP DATABASE tracebase WITH (FORCE)" \
  -c "ALTER DATABASE tracebase_restore RENAME TO tracebase" </dev/null

say "restored; migrating and starting the same images"
dc up -d --wait --wait-timeout 300 --no-build || die "the stack did not come back healthy: dc logs migrate auth-migrate tracebase-api tracebase-web"
say "done. If something is wrong: deploy/vps/restore.sh $safety"
