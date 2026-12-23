#!/usr/bin/env bash
# Tracebase and Conduit share their sign-in code (web/lib/auth*.ts, client-ip.ts,
# components/auth/**, ...). A fix that lands in one app only is how Tracebase ended
# up without Conduit's auth hardening (AUDIT-2 XDX-17). This check fails on drift
# nobody has explained.
#
# scripts/shared-auth.lock records, per file, the sha256 of Conduit's copy at the
# last review (CRLF folded to LF):
#   shared   Tracebase's copy must be byte-identical to that recorded Conduit copy.
#   tracked  Tracebase's copy differs on purpose (the note says how); only Conduit's
#            side is compared, so a new Conduit change is noticed and reviewed.
#
# With a Conduit checkout (CONDUIT_DIR, default ../conduit next to this repo) the
# recorded hashes are also compared with Conduit's files at CONDUIT_REF (default
# HEAD). Without one (CI), only Tracebase's shared copies are checked.
#
#   scripts/check-shared-auth.sh            check
#   scripts/check-shared-auth.sh --update   after porting or explaining a Conduit
#                                           change: record Conduit's current hashes
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
lock="$root/scripts/shared-auth.lock"
conduit="${CONDUIT_DIR:-$root/../conduit}"
ref="${CONDUIT_REF:-HEAD}"
update=false
[[ "${1:-}" == "--update" ]] && update=true

sha() {
  # stdin -> hex sha256, CRLF folded to LF (one repo is edited on Windows).
  tr -d '\r' | if command -v sha256sum >/dev/null; then sha256sum; else shasum -a 256; fi | cut -d' ' -f1
}

have_conduit=false
if git -C "$conduit" rev-parse --verify --quiet "$ref^{commit}" >/dev/null 2>&1; then
  have_conduit=true
fi
conduit_sha() {
  git -C "$conduit" show "$ref:$1" 2>/dev/null | sha || true
}
conduit_has() {
  git -C "$conduit" cat-file -e "$ref:$1" 2>/dev/null
}

# Lines in Tracebase's auth config that must stay, whatever else changes in it.
required_markers=(
  'web/lib/auth.ts|disabledPaths: ["/token", ...ORGANIZATION_PATHS]'
  'web/lib/auth.ts|checkedAuthSecret('
  'web/lib/auth.ts|ipAddress: clientIpOptions(process.env, baseURL)'
)

if $update && ! $have_conduit; then
  echo "--update needs a Conduit checkout at $conduit (set CONDUIT_DIR)." >&2
  exit 2
fi

failures=0
fail() {
  echo "FAIL $*" >&2
  failures=$((failures + 1))
}

out=""
while IFS= read -r line || [[ -n "$line" ]]; do
  if [[ -z "$line" || "$line" == \#* ]]; then
    out+="$line"$'\n'
    continue
  fi
  read -r mode recorded path note <<<"$line"
  if [[ "$mode" != "shared" && "$mode" != "tracked" ]]; then
    fail "$path: unknown mode '$mode' in $(basename "$lock")"
    out+="$line"$'\n'
    continue
  fi

  if $have_conduit; then
    if ! conduit_has "$path"; then
      fail "$path: gone from Conduit ($ref). Drop it from the lock or point it at the new file."
    else
      current="$(conduit_sha "$path")"
      if $update; then
        recorded="$current"
      elif [[ "$current" != "$recorded" ]]; then
        fail "$path: Conduit changed it since the last review. Port the change (or say in the note why not), then run $0 --update."
      fi
    fi
  fi

  if [[ "$mode" == "shared" ]]; then
    if [[ ! -f "$root/$path" ]]; then
      fail "$path: missing from Tracebase."
    elif [[ "$(sha <"$root/$path")" != "$recorded" ]]; then
      fail "$path: Tracebase's copy differs from Conduit's. Make the same change in Conduit, or mark it tracked with a note."
    fi
  fi
  out+="$mode $recorded $path${note:+ $note}"$'\n'
done <"$lock"

for marker in "${required_markers[@]}"; do
  file="${marker%%|*}"
  text="${marker#*|}"
  grep -qF -- "$text" "$root/$file" || fail "$file: lost required line: $text"
done

if $update; then
  printf '%s' "$out" >"$lock"
  echo "Recorded Conduit's hashes at $(git -C "$conduit" rev-parse --short "$ref")."
fi

if ((failures > 0)); then
  echo "$failures shared-auth problem(s)." >&2
  exit 1
fi
if $have_conduit; then
  echo "Shared auth files match Conduit ($ref)."
else
  echo "Shared auth files match the recorded Conduit copies (no Conduit checkout at $conduit, so Conduit itself wasn't compared)."
fi
