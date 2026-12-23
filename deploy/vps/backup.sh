#!/usr/bin/env bash
# Dump the Tracebase database (pg_dump custom format), keep the newest BACKUP_KEEP (14),
# and optionally copy each dump off the machine with rclone or the aws CLI.
#
#   deploy/vps/backup.sh                 one backup now (systemd: tracebase-backup.timer)
#   deploy/vps/backup.sh --list          list local backups
#
# Settings in deploy/vps/.env: BACKUP_DIR (/srv/backups/tracebase), BACKUP_KEEP (14),
# BACKUP_RCLONE_REMOTE (e.g. b2:my-bucket/tracebase), BACKUP_S3_URI (s3://bucket/tracebase).
# The dump holds the database only. Back up .env separately: without its
# TRACEBASE_SECRETS_KEY, the sealed model keys in a restored database are unreadable.
set -euo pipefail
# shellcheck source=deploy/vps/lib.sh
. "$(dirname "$0")/lib.sh"

require_env_file
dir=${BACKUP_DIR:-$(env_get BACKUP_DIR)}
dir=${dir:-/srv/backups/tracebase}
keep=${BACKUP_KEEP:-$(env_get BACKUP_KEEP)}
keep=${keep:-14}
[[ $keep =~ ^[1-9][0-9]*$ ]] || die "BACKUP_KEEP must be a positive number, got '$keep'"

if [ "${1:-}" = --list ]; then
  ls -lh "$dir"/tracebase-*.dump 2>/dev/null || echo "no backups in $dir"
  exit 0
fi

require_docker
[ -n "$(dc ps --status running -q db)" ] || die "the db container isn't running (deploy/vps/deploy.sh)"

umask 077
mkdir -p "$dir"
stamp=$(date -u +%Y%m%dT%H%M%SZ)
out="$dir/tracebase-$stamp.dump"
partial="$out.partial"
trap 'rm -f "$partial"' EXIT

say "dumping to $out"
dc exec -T db pg_dump -U tracebase -d tracebase --format=custom --compress=6 --no-owner </dev/null >"$partial"
# A dump pg_restore can't read is worse than none: check its table of contents.
dc exec -T db pg_restore --list >/dev/null <"$partial" || die "the new dump is unreadable; kept the old ones"
mv "$partial" "$out"
trap - EXIT
say "ok: $(du -h "$out" | cut -f1)"

# Keep the newest $keep (names sort by time).
find "$dir" -maxdepth 1 -name 'tracebase-*.dump' | sort -r | tail -n +"$((keep + 1))" |
  while IFS= read -r f; do rm -f "$f" && say "pruned $(basename "$f")"; done

remote=${BACKUP_RCLONE_REMOTE:-$(env_get BACKUP_RCLONE_REMOTE)}
s3=${BACKUP_S3_URI:-$(env_get BACKUP_S3_URI)}
if [ -n "$remote" ]; then
  command -v rclone >/dev/null || die "BACKUP_RCLONE_REMOTE is set but rclone isn't installed"
  rclone copy "$out" "$remote" && say "copied to $remote"
fi
if [ -n "$s3" ]; then
  command -v aws >/dev/null || die "BACKUP_S3_URI is set but the aws CLI isn't installed"
  aws s3 cp --only-show-errors "$out" "${s3%/}/$(basename "$out")" && say "copied to $s3"
fi
