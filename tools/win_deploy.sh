#!/bin/sh
# Build mod/ on Windows, install OniAiBridge into ONI mod folders (without killing a running game),
# sync agent/oni_ai to the Windows MCP service directory, and restart ONI-MCP-Server.
# Usage: tools/win_deploy.sh
# Override SSH command with WIN_SSH, e.g. WIN_SSH="ssh -o ProxyJump=txyun win11".
set -eu

REPO="$(cd "$(dirname "$0")/.." && pwd)"
PY="$REPO/agent/.venv/bin/python"
[ -x "$PY" ] || PY="python3"

if [ -z "${WIN_SSH:-}" ]; then
    if ssh -o BatchMode=yes -o ConnectTimeout=3 win11 "exit 0" >/dev/null 2>&1; then
        WIN_SSH="ssh -o BatchMode=yes win11"
    else
        WIN_SSH="ssh -o BatchMode=yes -o ProxyJump=txyun win11"
    fi
fi
echo "==> Using WIN_SSH: $WIN_SSH"

echo "==> Step 1/3: Building C# Mod on Windows..."
WIN_SSH="$WIN_SSH" sh "$REPO/tools/win_build.sh"

echo "==> Step 2/3: Syncing Python MCP package (agent/oni_ai)..."
REMOTE_MCP='C:\Users\saruo\ai_oni_mcp'
COPYFILE_DISABLE=1 tar --no-xattrs --exclude '__pycache__' --exclude '*.pyc' --exclude '._*' \
    -C "$REPO" -czf - agent/oni_ai | $WIN_SSH \
    "(if not exist \"$REMOTE_MCP\\agent\" mkdir \"$REMOTE_MCP\\agent\") & (if exist \"$REMOTE_MCP\\agent\\oni_ai\" rmdir /s /q \"$REMOTE_MCP\\agent\\oni_ai\") & tar -xzf - -C \"$REMOTE_MCP\""

echo "==> Step 3/3: Installing Mod DLL & restarting ONI-MCP-Server..."
PS_SCRIPT='
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$buildMod = "C:\Users\saruo\ai_oni_build\hermes_build\mod"
$dll = Join-Path $buildMod "bin\Release\net48\OniAiBridge.dll"
if (-not (Test-Path $dll)) { throw "Built DLL not found: $dll" }

$targets = @(
    "C:\Users\saruo\Documents\Klei\OxygenNotIncluded\mods\Local\OniAiBridge",
    "F:\saruo\Documents\Klei\OxygenNotIncluded\mods\dev\OniAiBridge"
)
foreach ($dir in $targets) {
    $parent = Split-Path -Parent $dir
    if (-not (Test-Path $parent)) { continue }
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    Copy-Item -Force (Join-Path $buildMod "mod.yaml") (Join-Path $dir "mod.yaml")
    Copy-Item -Force (Join-Path $buildMod "mod_info.yaml") (Join-Path $dir "mod_info.yaml")
    try {
        Copy-Item -Force $dll (Join-Path $dir "OniAiBridge.dll")
        Write-Output "[OK] Installed OniAiBridge.dll -> $dir"
    } catch {
        Write-Output "[WARN] Could not overwrite $dir\OniAiBridge.dll (game is running and locking DLL). Exit ONI and re-run tools/win_deploy.sh to load new C# Mod."
    }
}

$taskName = "ONI-MCP-Server"
if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    Get-CimInstance Win32_Process |
        Where-Object { $_.Name -eq "python.exe" -and $_.CommandLine -like "*oni_ai.mcp_server*" } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Milliseconds 500
    Start-ScheduledTask -TaskName $taskName
    $ok = $false
    for ($i = 0; $i -lt 10; $i++) {
        Start-Sleep -Milliseconds 500
        $conn = Get-NetTCPConnection -LocalPort 8766 -State Listen -ErrorAction SilentlyContinue
        if ($conn) {
            $addr = ($conn | Select-Object -First 1).LocalAddress
            Write-Output "[OK] $taskName listening on ${addr}:8766"
            $ok = $true
            break
        }
    }
    if (-not $ok) { throw "$taskName did not bind port 8766 within 5s" }
} else {
    Write-Output "[SKIP] Scheduled task $taskName not registered on target host."
}
'

ENC="$("$PY" -c 'import base64, sys; print(base64.b64encode(sys.stdin.read().encode("utf-16le")).decode("ascii"))' <<EOF
$PS_SCRIPT
EOF
)"

$WIN_SSH "powershell -NoProfile -ExecutionPolicy Bypass -EncodedCommand $ENC"
echo "==> Deploy finished."
