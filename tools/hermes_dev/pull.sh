#!/bin/sh
# Fetch Hermes's working copy from txyun into .gameref/hermes_pull and show what changed
# relative to the baseline saved by push.sh. Nothing in the repo itself is modified.
# Usage: tools/hermes_dev/pull.sh          # fetch and list changed files
#        tools/hermes_dev/pull.sh --apply  # copy the fetched changes into the repo
set -eu

REPO="$(cd "$(dirname "$0")/../.." && pwd)"
HOST="${HERMES_HOST:-txyun}"
DEST="${HERMES_DEV_DEST:-/opt/hermes/workspace/ai_oni_dev}"
BASE="$REPO/.gameref/hermes_base"
PULL="$REPO/.gameref/hermes_pull"

if [ "${1:-}" = "--apply" ]; then
    [ -d "$PULL" ] || { echo "nothing fetched yet" >&2; exit 1; }
    # AGENTS.md in the working copy carries the environment addendum, and the protocol is
    # owned by the reviewer; neither is ever copied back. Deletions are reported, not applied.
    rsync -a --itemize-changes --checksum \
        --exclude '/AGENTS.md' --exclude '/docs/PROTOCOL.md' --exclude '/.gameref/hermes_*' \
        "$PULL/" "$REPO/" | grep -v '/$' || true
    (diff -rq "$BASE" "$PULL" 2>/dev/null || true) | grep "^Only in $BASE" \
        | sed 's/^/deleted in working copy, NOT applied: /' || true
    exit 0
fi

rm -rf "$PULL"
mkdir -p "$PULL"
ssh -o BatchMode=yes "$HOST" "tar -C '$DEST' --exclude './agent/.venv' --exclude '__pycache__' --exclude '.pytest_cache' -czf - ." \
    | tar -C "$PULL" -xzf -
echo "fetched to $PULL"
echo "--- changes relative to baseline"
diff -rq "$BASE" "$PULL" || true
