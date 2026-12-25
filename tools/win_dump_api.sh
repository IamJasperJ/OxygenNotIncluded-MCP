#!/bin/sh
# Export signatures of game types into .gameref/api/ using the dump tool on the Windows machine.
# Usage: tools/win_dump_api.sh TypeName [TypeName ...]
#   Nested types use '+', generics use a backtick and arity, e.g. 'StatusItemGroup+Entry' 'Components+Cmps`1'.
#   Look up exact names in .gameref/api/types.txt first.
# Override the SSH command with WIN_SSH, e.g. WIN_SSH="ssh -o ProxyJump=txyun win11".
set -eu

[ "$#" -ge 1 ] || { echo "usage: $0 TypeName [TypeName ...]" >&2; exit 2; }

REPO="$(cd "$(dirname "$0")/.." && pwd)"
WIN_SSH="${WIN_SSH:-ssh win11}"
REMOTE_DIR='C:\Users\saruo\ai_oni_build\hermes_build'
TOOL='C:\Users\saruo\ai_oni_build\tools\dump_game_api.ps1'
GAME_LIBS='F:\SteamLibrary\steamapps\common\OxygenNotIncluded\OxygenNotIncluded_Data\Managed'

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
mkdir -p "$STAGE/send" "$STAGE/recv"
printf '%s\n' "$@" > "$STAGE/send/types.list"

COPYFILE_DISABLE=1 tar -C "$STAGE/send" -czf - types.list | $WIN_SSH \
    "(if not exist \"$REMOTE_DIR\" mkdir \"$REMOTE_DIR\") & (if exist \"$REMOTE_DIR\\dump_out\" rmdir /s /q \"$REMOTE_DIR\\dump_out\") & tar -xzf - -C \"$REMOTE_DIR\" && powershell -NoProfile -ExecutionPolicy Bypass -File \"$TOOL\" -ManagedDir \"$GAME_LIBS\" -OutDir \"$REMOTE_DIR\\dump_out\" -TypeListFile \"$REMOTE_DIR\\types.list\"" \
    | tail -n 5

$WIN_SSH "tar -czf - -C \"$REMOTE_DIR\\dump_out\" ." | tar -xzf - -C "$STAGE/recv"

mkdir -p "$REPO/.gameref/api"
echo "--- resolve"
cat "$STAGE/recv/resolve.txt" 2>/dev/null || true
count=0
for f in "$STAGE/recv"/*.txt; do
    name="$(basename "$f")"
    case "$name" in types.txt|resolve.txt) continue ;; esac
    cp "$f" "$REPO/.gameref/api/$name"
    count=$((count + 1))
    echo "exported .gameref/api/$name"
done
echo "$count file(s) exported"

LIST="$REPO/tools/dump_game_api_types.list"
if [ -f "$LIST" ]; then
    for t in "$@"; do
        grep -qxF "$t" "$LIST" || printf '%s\n' "$t" >> "$LIST"
    done
fi
