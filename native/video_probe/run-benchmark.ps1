[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Video,
    [ValidateRange(1,600)][int]$Seconds = 60,
    [ValidateSet('sw','hw','render','play')][string[]]$Modes = @('sw','hw','render','play'),
    [ValidateSet('highres','legacy')][string]$Timer = 'highres',
    [string]$FfmpegArchive
)

$ErrorActionPreference = 'Stop'
if (-not [Environment]::Is64BitOperatingSystem) { throw 'Windows x64 required.' }
$clip = (Resolve-Path -LiteralPath $Video).Path
if (-not (Test-Path -LiteralPath $clip -PathType Leaf)) { throw 'Video must be a local file.' }
$exe = Join-Path $PSScriptRoot 'pixelscope_video_probe.exe'
$build = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'build-info.json') -Raw | ConvertFrom-Json
if ((Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash -ne $build.exe_sha256) {
    throw 'Probe EXE SHA-256 mismatch.'
}
$lock = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'ffmpeg-lock.json') -Raw | ConvertFrom-Json
if ($build.ffmpeg_sha256 -ne $lock.sha256) { throw 'EXE and FFmpeg lock mismatch.' }
$cache = Join-Path $PSScriptRoot 'ffmpeg-cache'
$sdk = & (Join-Path $PSScriptRoot 'prepare-ffmpeg.ps1') -Destination $cache -ArchivePath $FfmpegArchive
# Use the freshly verified DLL directory as the application directory so the
# Windows loader binds the matching DLLs, not a preinstalled FFmpeg on PATH.
$bin = Join-Path $sdk 'bin'
$probe = Join-Path $bin 'pixelscope_video_probe.exe'
Copy-Item -LiteralPath $exe -Destination $probe
$gpu = @()
try {
    $gpu = @(Get-CimInstance -ClassName Win32_VideoController |
        Select-Object Name, DriverVersion, CurrentRefreshRate)
} catch {
    Write-Warning 'GPU inventory unavailable; probe can still run.'
}
$results = @()
$bad = $false
try {
    foreach ($mode in $Modes) {
        Write-Host "Running $mode for $Seconds media seconds..."
        $stdout = Join-Path (Split-Path -Parent $sdk) "$mode-out.txt"
        $stderr = Join-Path (Split-Path -Parent $sdk) "$mode-err.txt"
        # Windows file names cannot contain double quotes. Explicitly quote the
        # absolute file path for Start-Process (including paths with spaces).
        $p = Start-Process -FilePath $probe -ArgumentList @(('"' + $clip + '"'), $mode, "$Seconds", $Timer) `
            -WorkingDirectory $bin -NoNewWindow -Wait -PassThru `
            -RedirectStandardOutput $stdout -RedirectStandardError $stderr
        $metrics = $null
        try {
            $metrics = Get-Content -LiteralPath $stdout -Raw | ConvertFrom-Json
        } catch {
            # An early decoder/driver failure may produce no JSON.
        }
        $errors = @(Get-Content -LiteralPath $stderr | Where-Object {
            $_ -match '^(probe failed: |[A-Za-z0-9_ ()/-]+ (HRESULT=0x[0-9a-fA-F]+|FFmpeg error=-?\d+)$)'
        })
        $ok = ($p.ExitCode -eq 0 -and $null -ne $metrics -and $metrics.completed -eq $true -and $metrics.mode -eq $mode)
        if (-not $ok) { $bad = $true }
        $results += [ordered]@{
            mode = $mode
            exit_code = $p.ExitCode
            completed = $ok
            metrics = $metrics
            errors = $errors
        }
        Write-Host ("{0}: exit={1}; completed={2}" -f $mode, $p.ExitCode, $ok)
    }
    $report = [ordered]@{
        schema = 1
        build = $build
        ffmpeg = $lock.version
        os_version = [Environment]::OSVersion.VersionString
        logical_cpu_count = [Environment]::ProcessorCount
        gpu = $gpu
        requested_seconds = $Seconds
        requested_timer = $Timer
        results = $results
    }
    $name = 'benchmark-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [guid]::NewGuid().ToString('N').Substring(0,8) + '.json'
    $reportFile = Join-Path $PSScriptRoot $name
    $report | ConvertTo-Json -Depth 12 | Set-Content -LiteralPath $reportFile -Encoding UTF8
    Write-Host "Share only this report: $name"
} finally {
    Remove-Item -LiteralPath (Split-Path -Parent $sdk) -Recurse -Force
}
if ($bad) { exit 2 }
exit 0
