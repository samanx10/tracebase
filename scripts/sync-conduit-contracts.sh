#!/usr/bin/env bash
# Copy Conduit's MCP contract fixtures (conduit/contracts/mcp) into
# api/tests/contracts/conduit-mcp, where test_conduit_contract.py serves them
# from a stand-in gateway. Conduit's gateway test produces them; see its
# contracts/mcp/README.md.
#
#   scripts/sync-conduit-contracts.sh           copy them
#   scripts/sync-conduit-contracts.sh --check   fail if the copies differ (CI)
#
# Needs a Conduit checkout next to this repo, or CONDUIT_DIR.
set -euo pipefail

HERE=$(cd "$(dirname "$0")/.." && pwd)
CONDUIT=${CONDUIT_DIR:-$HERE/../conduit}
SRC="$CONDUIT/contracts/mcp"
DST="$HERE/api/tests/contracts/conduit-mcp"

if [ ! -f "$SRC/manifest.json" ]; then
  echo "No Conduit contract fixtures at $SRC. Set CONDUIT_DIR to a Conduit checkout." >&2
  exit 1
fi

if [ "${1:-}" = "--check" ]; then
  if diff -r --exclude=README.md "$SRC" "$DST"; then
    echo "Conduit contract fixtures match."
    exit 0
  fi
  echo "api/tests/contracts/conduit-mcp differs from Conduit's contracts/mcp: run scripts/sync-conduit-contracts.sh and commit." >&2
  exit 1
fi

mkdir -p "$DST"
find "$DST" -name '*.json' -delete
cp "$SRC"/*.json "$DST"/
echo "Copied $(ls "$DST" | wc -l | tr -d ' ') files from $SRC"
