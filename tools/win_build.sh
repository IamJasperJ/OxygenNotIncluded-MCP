#!/bin/sh
# Compile-check mod/ on the Windows machine that has the game. Does NOT install anything.
# Usage: tools/win_build.sh
# Override the SSH command with WIN_SSH, e.g. WIN_SSH="ssh -o ProxyJump=txyun win11".
set -eu

REPO="$(cd "$(dirname "$0")/.." && pwd)"
WIN_SSH="${WIN_SSH:-ssh win11}"
REMOTE_DIR='C:\Users\saruo\ai_oni_build\hermes_build'
GAME_LIBS='F:\SteamLibrary\steamapps\common\OxygenNotIncluded\OxygenNotIncluded_Data\Managed'

# COPYFILE_DISABLE keeps macOS "._*" files out; harmless elsewhere.
COPYFILE_DISABLE=1 tar --exclude bin --exclude obj --exclude '._*' -C "$REPO" -czf - mod | $WIN_SSH \
    "(if exist \"$REMOTE_DIR\\mod\" rmdir /s /q \"$REMOTE_DIR\\mod\") & (if not exist \"$REMOTE_DIR\" mkdir \"$REMOTE_DIR\") & tar -xzf - -C \"$REMOTE_DIR\" && cd /d \"$REMOTE_DIR\\mod\" && set DOTNET_CLI_UI_LANGUAGE=en&& dotnet build -c Release -nologo -p:GameLibsDir=\"$GAME_LIBS\""
