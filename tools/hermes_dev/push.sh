#!/bin/sh
# Push a full working copy of the repo to the hermes container workspace on txyun so that
# Hermes can write code there, and keep an identical local baseline for reviewing its changes.
# Host path /opt/hermes/workspace/ai_oni_dev is /workspace/ai_oni_dev inside the container.
# The remote copy is REPLACED (except agent/.venv); pull and review first if it has unreviewed work.
set -eu

REPO="$(cd "$(dirname "$0")/../.." && pwd)"
HOST="${HERMES_HOST:-txyun}"
DEST="${HERMES_DEV_DEST:-/opt/hermes/workspace/ai_oni_dev}"
OWNER="${HERMES_OWNER:-10000:10000}"
BASE="$REPO/.gameref/hermes_base"

rm -rf "$BASE"
mkdir -p "$BASE"
# Everything the coder needs; no VCS data, virtualenvs, build output or old test records.
COPYFILE_DISABLE=1 tar --no-xattrs -C "$REPO" \
    --exclude './.git' --exclude './agent/.venv' --exclude '__pycache__' --exclude '.pytest_cache' \
    --exclude './mod/bin' --exclude './mod/obj' --exclude '.DS_Store' --exclude '._*' \
    --exclude './.gameref/hermes_base' --exclude './.gameref/hermes_pull' --exclude './.gameref/*.log' \
    -cf - . | tar -C "$BASE" -xf -
# The coder's AGENTS.md is the project one plus the environment addendum.
cat "$REPO/tools/hermes_dev/AGENTS.addendum.md" >> "$BASE/AGENTS.md"

COPYFILE_DISABLE=1 tar --no-xattrs -C "$BASE" -czf - . | ssh -o BatchMode=yes "$HOST" "
    set -eu
    mkdir -p '$DEST'
    find '$DEST' -mindepth 1 -maxdepth 1 ! -name agent -exec rm -rf {} +
    if [ -d '$DEST/agent' ]; then find '$DEST/agent' -mindepth 1 -maxdepth 1 ! -name .venv -exec rm -rf {} +; fi
    tar -C '$DEST' -xzf -
    chown -R '$OWNER' '$DEST'
    echo pushed to $HOST:$DEST
"
echo "baseline saved at $BASE"
