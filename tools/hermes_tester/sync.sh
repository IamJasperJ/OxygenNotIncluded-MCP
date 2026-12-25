#!/bin/sh
# Sync the files the Hermes tester needs to the hermes container workspace on txyun.
# Host path /opt/hermes/workspace/ai_oni is /workspace/ai_oni inside the container.
# Only source copies are replaced; the tester's own reports/ and scratch/ are kept.
set -eu

REPO="$(cd "$(dirname "$0")/../.." && pwd)"
HOST="${HERMES_HOST:-txyun}"
DEST="${HERMES_DEST:-/opt/hermes/workspace/ai_oni}"
OWNER="${HERMES_OWNER:-10000:10000}"

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

mkdir -p "$STAGE/docs" "$STAGE/agent" "$STAGE/mod" "$STAGE/history" "$STAGE/tasks"
cp "$REPO/tools/hermes_tester/AGENTS.md" "$STAGE/AGENTS.md"
cp "$REPO/docs/PROTOCOL.md" "$STAGE/docs/"
cp -R "$REPO/agent/oni_ai" "$STAGE/agent/"
cp "$REPO/mod/README.md" "$STAGE/mod/"
cp -R "$REPO/mod/src" "$STAGE/mod/"
cp "$REPO"/tools/hermes_tester/tasks/*.md "$STAGE/tasks/"
for f in "$REPO"/.gameref/runtime_test_*.md; do
    [ -e "$f" ] && cp "$f" "$STAGE/history/"
done
find "$STAGE" -name '__pycache__' -type d -prune -exec rm -rf {} +
find "$STAGE" -name '.DS_Store' -delete

# COPYFILE_DISABLE keeps macOS "._*" resource-fork files out of the archive.
COPYFILE_DISABLE=1 tar --no-xattrs -C "$STAGE" -czf - . | ssh -o BatchMode=yes "$HOST" "
    set -eu
    mkdir -p '$DEST/reports' '$DEST/scratch'
    rm -rf '$DEST/docs' '$DEST/agent' '$DEST/mod' '$DEST/history' '$DEST/tasks' '$DEST/AGENTS.md'
    tar -C '$DEST' -xzf -
    chown -R '$OWNER' '$DEST'
    echo synced to $HOST:$DEST
    ls '$DEST'
"
