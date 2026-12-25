# Dump ONI game API signatures (Windows, needs dotnet SDK 6+; restores one NuGet package: System.Reflection.MetadataLoadContext).
# Why not plain reflection: the game assemblies use default interface methods, which Windows PowerShell 5.1 (.NET Framework CLR)
# cannot load (TypeLoadException "Non-abstract, non-.cctor method in an interface"). The helper project tools\dump_game_api
# reads metadata without loading code, so it works regardless.
# Usage:
#   powershell -NoProfile -ExecutionPolicy Bypass -File dump_game_api.ps1 -ManagedDir <...\Managed> -OutDir <dir> `
#       -TypeNames Game,Grid,'Grid+SceneLayer' [-TypeListFile types.list]
# Output in OutDir: types.txt, resolve.txt, <TypeFullName>.txt per target.
param(
    [Parameter(Mandatory = $true)][string]$ManagedDir,
    [Parameter(Mandatory = $true)][string]$OutDir,
    [string[]]$TypeNames = @(),
    [string]$TypeListFile = ''
)
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$proj = Join-Path $PSScriptRoot 'dump_game_api\DumpGameApi.csproj'
$argv = @('run', '--project', $proj, '-c', 'Release', '--', $ManagedDir, $OutDir)
if ($TypeListFile -ne '') { $argv += ('@' + $TypeListFile) }
$argv += $TypeNames
& dotnet @argv
exit $LASTEXITCODE
