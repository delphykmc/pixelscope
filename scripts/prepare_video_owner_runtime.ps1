# Stage/reuse the exact native artifact pinned by this application checkout.
# Run in the PowerShell process that will launch PixelScope.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Archive,
    [string]$Python = '',
    [string]$RuntimeDirectory = '',
    [string]$Bridge = '' # Optional exact local DLL, e.g. CI's immutable checkout.
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$Archive = (Resolve-Path -LiteralPath $Archive).Path
if (-not (Test-Path -LiteralPath $Archive -PathType Leaf)) { throw 'Archive must be a file' }
if ($Bridge) { $Bridge = (Resolve-Path -LiteralPath $Bridge).Path }
if (-not $Python) {
    $localPython = Join-Path $root '.venv\Scripts\python.exe'
    if (Test-Path -LiteralPath $localPython -PathType Leaf) { $Python = $localPython }
    else { $Python = 'python' }
}
# Bare python can resolve multiple Applications on PATH; choose exactly the
# first (the shell's usual resolution), not a stringified array of paths.
$pythonCommand = Get-Command $Python -CommandType Application -ErrorAction Stop |
    Select-Object -First 1
$Python = $pythonCommand.Source
$previousPythonPath = $env:PYTHONPATH
Push-Location $root
try {
    $env:PYTHONPATH = Join-Path $root 'src'
    $pinCode = @'
import json
from pathlib import Path
from pixelscope.video import runtime as r
if Path(r.__file__).resolve() != (Path.cwd() / "src/pixelscope/video/runtime.py").resolve():
    raise RuntimeError("Runtime import does not match application checkout")
print(json.dumps(dict(source=r.BRIDGE_SOURCE_COMMIT,commit=r.BRIDGE_ARTIFACT_COMMIT,path=r.BRIDGE_ARTIFACT_PATH,sha=r.BRIDGE_SHA256)))
'@
    $pinJson = $pinCode | & $Python -
    if ($LASTEXITCODE -ne 0) { throw 'Cannot read runtime pin from this checkout' }
    $pin = $pinJson | ConvertFrom-Json
    if ($pin.source -notmatch '^[0-9a-f]{40}$' -or $pin.commit -notmatch '^[0-9a-f]{40}$' -or $pin.sha -notmatch '^[0-9a-f]{64}$') {
        throw 'Invalid runtime pin'
    }
    if ($pin.path -ne "phone-candidates/$($pin.source)/pixelscope_video_bridge.dll") {
        throw 'Invalid pinned artifact path'
    }
    $temp = Join-Path $root 'temp'
    New-Item -ItemType Directory -Path $temp -Force | Out-Null
    if (-not $RuntimeDirectory) {
        $RuntimeDirectory = Join-Path $temp "video-runtime-$($pin.sha.Substring(0,12))"
    }
    if (-not [IO.Path]::IsPathRooted($RuntimeDirectory)) {
        throw 'RuntimeDirectory must be absolute'
    }
    if (-not (Test-Path -LiteralPath $RuntimeDirectory)) {
        if (-not $Bridge) {
            git fetch origin artifacts/native-video-phone-candidate
            if ($LASTEXITCODE -ne 0) { throw 'Artifact branch fetch failed' }
            $artifact = Join-Path $temp "phone-artifact-$($pin.commit.Substring(0,12))"
            if (-not (Test-Path -LiteralPath $artifact)) {
                git worktree add --detach $artifact $pin.commit
                if ($LASTEXITCODE -ne 0) { throw 'Pinned artifact checkout failed' }
            }
            $artifactHead = git -C $artifact rev-parse HEAD
            if ($LASTEXITCODE -ne 0 -or "$artifactHead".Trim() -ne $pin.commit) {
                throw 'Artifact worktree does not match application pin'
            }
            $Bridge = Join-Path $artifact $pin.path
        }
        $actual = (Get-FileHash -LiteralPath $Bridge -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($actual -ne $pin.sha) {
            throw "Bridge hash mismatch: expected=$($pin.sha.Substring(0,8)), actual=$($actual.Substring(0,8))"
        }
        & $Python -c 'import sys; from pixelscope.video.runtime import stage_owner_runtime; stage_owner_runtime(*sys.argv[1:])' $Bridge $Archive $RuntimeDirectory
        if ($LASTEXITCODE -ne 0) { throw 'Runtime staging failed' }
        Write-Host 'Pinned runtime staged.'
    }
    else {
        Write-Host 'Reusing existing runtime; checking every DLL against the app pin.'
    }
    # Fail closed on tampered/stale runtime, without overwriting or loading any DLL.
    & $Python -c 'import sys; from pixelscope.video.runtime import _verified_files; _verified_files(sys.argv[1])' $RuntimeDirectory
    if ($LASTEXITCODE -ne 0) { throw 'Runtime verification failed; use a fresh runtime directory' }
    $env:PIXELSCOPE_VIDEO_RUNTIME_DIR = $RuntimeDirectory
    $env:PIXELSCOPE_FFMPEG_ARCHIVE = $Archive
    Write-Host "Video runtime ready: source=$($pin.source.Substring(0,8)), DLL=$($pin.sha.Substring(0,8))"
    Write-Host ('Set-Location -LiteralPath "{0}"' -f $root)
    Write-Host ('Run in this PowerShell: & "{0}" -m pixelscope' -f $Python)
}
catch {
    $env:PYTHONPATH = $previousPythonPath
    throw
}
finally {
    Pop-Location
}
