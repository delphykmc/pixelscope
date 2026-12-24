[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Video,
    [ValidateRange(1,600)][int]$Seconds = 60,
    [ValidateSet('sw','hw','render','play')][string[]]$Modes = @('sw','hw','render','play'),
    [ValidateSet('highres','legacy')][string]$Timer = 'highres',
    [string]$FfmpegArchive,
    [switch]$AllowVfr,
    [switch]$AllowShort
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'probe-support.ps1')
$sdk = $null; $lease = $null; $build = $null; $lock = $null
$gpu = @(); $results = @(); $inputInfo = $null; $bad = $false
$effective = $Seconds
$stage = 'input_validation'
try {
    if (-not [Environment]::Is64BitOperatingSystem) { throw 'Windows x64 required.' }
    $clip = (Resolve-Path -LiteralPath $Video).Path
    if (-not (Test-Path -LiteralPath $clip -PathType Leaf)) { throw 'Video must be a local file.' }
    $stage = 'build_verification'
    $exe = Join-Path $PSScriptRoot 'pixelscope_video_probe.exe'
    $build = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'build-info.json') -Raw | ConvertFrom-Json
    if ((Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash -ne $build.exe_sha256) { throw 'Probe EXE SHA-256 mismatch.' }
    $lock = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'ffmpeg-lock.json') -Raw | ConvertFrom-Json
    if ($build.ffmpeg_sha256 -ne $lock.sha256) { throw 'EXE and FFmpeg lock mismatch.' }
    $stage = 'ffmpeg_provisioning'
    $cache = Join-Path $PSScriptRoot 'ffmpeg-cache'
    $lease = Enter-ProbeCache $cache
    $sdk = & (Join-Path $PSScriptRoot 'prepare-ffmpeg.ps1') -Destination $cache -ArchivePath $FfmpegArchive
    $bin = Join-Path $sdk 'bin'
    $probe = Join-Path $bin 'pixelscope_video_probe.exe'
    Copy-Item -LiteralPath $exe -Destination $probe
    $stage = 'input_preflight'
    $inputInfo = Get-ProbeInput (Join-Path $bin 'ffprobe.exe') $clip $Seconds
    if ($AllowShort -and $inputInfo.duration_s -gt 0 -and $inputInfo.duration_s -lt $Seconds) {
        $effective = [Math]::Max(1, [int][Math]::Floor($inputInfo.duration_s))
    }
    Write-Host ("Input: {0} {1} {2}x{3} transfer={4} primaries={5} duration={6}s; packet gaps min={7}ms max={8}ms" -f
        $inputInfo.codec,$inputInfo.pix_fmt,$inputInfo.width,$inputInfo.height,$inputInfo.color_transfer,
        $inputInfo.color_primaries,$inputInfo.duration_s,$inputInfo.packet_timing.min_pts_interval_ms,$inputInfo.packet_timing.max_pts_interval_ms)
    try { $gpu = @(Get-CimInstance -ClassName Win32_VideoController | Select-Object Name, DriverVersion, CurrentRefreshRate) }
    catch { Write-Warning 'GPU inventory unavailable; probe can still run.' }
    $stage = 'mode_execution'
    foreach ($mode in $Modes) {
        $reasons = @(Get-ProbeReasons $inputInfo $mode $effective $AllowVfr.IsPresent)
        $metrics = $null; $errors = @(); $exitCode = 2; $ok = $false
        if ($reasons.Count -gt 0) {
            # If metadata already rejects, include independent demux timing evidence,
            # but do not mislabel packets as decoded frames.
            if (-not $AllowVfr -and $inputInfo.packet_timing.violation_count -gt 0) { $reasons += 'NON_CFR_PACKET_PTS_CANDIDATE' }
            $metrics = [ordered]@{ mode = $mode; completed = $false; rejected_reasons = $reasons
                codec = $inputInfo.codec; pix_fmt = $inputInfo.pix_fmt; width = $inputInfo.width; height = $inputInfo.height
                color_transfer = $inputInfo.color_transfer; color_primaries = $inputInfo.color_primaries
                color_space = $inputInfo.color_space; rotation_deg = $inputInfo.rotation_deg
                min_pts_interval_ms = $null; max_pts_interval_ms = $null; violation_frame_indices = @()
                pts_sample_count = 0; playback_submission_target_met = $false }
        } else {
            Write-Host "Running $mode for $effective media seconds..."
            $stdout = Join-Path (Split-Path -Parent $sdk) "$mode-out.txt"
            $stderr = Join-Path (Split-Path -Parent $sdk) "$mode-err.txt"
            try {
                $argsForProbe = @(('"' + $clip + '"'), $mode, "$effective", $Timer)
                if ($AllowVfr) { $argsForProbe += 'allow-vfr' }
                $p = Start-Process -FilePath $probe -ArgumentList $argsForProbe -WorkingDirectory $bin -NoNewWindow -Wait -PassThru -RedirectStandardOutput $stdout -RedirectStandardError $stderr
                $exitCode = $p.ExitCode
                try { $metrics = Get-Content -LiteralPath $stdout -Raw | ConvertFrom-Json } catch {}
                $errors = @(Get-Content -LiteralPath $stderr | Where-Object {
                    $_ -match '^(probe failed: [A-Za-z0-9_ ()./-]+|[A-Za-z0-9_ ()/-]+ (HRESULT=0x[0-9a-fA-F]+|FFmpeg error=-?\d+))$'
                })
                $ok = ($exitCode -eq 0 -and $null -ne $metrics -and $metrics.completed -eq $true -and $metrics.mode -eq $mode)
                if ($null -ne $metrics) { $reasons = @($metrics.rejected_reasons | Where-Object { $_ }) }
                if (-not $ok -and $reasons.Count -eq 0) { $reasons = @('NATIVE_PROCESS_FAILED_OR_INCOMPLETE') }
            } catch { $reasons = @('NATIVE_PROCESS_LAUNCH_OR_REPORT_FAILED') }
            if ($null -eq $metrics) {
                $metrics = [ordered]@{ mode = $mode; completed = $false; rejected_reasons = $reasons; playback_submission_target_met = $false }
            }
        }
        if (-not $ok) { $bad = $true }
        $results += [ordered]@{ mode = $mode; exit_code = $exitCode; completed = $ok; metrics = $metrics; rejected_reasons = $reasons; errors = $errors }
        Write-Host ("{0}: exit={1}; completed={2}" -f $mode, $exitCode, $ok)
        foreach ($reason in $reasons) { Write-Host "  Rejected: $reason" }
        foreach ($err in $errors) { Write-Host "  $err" }
    }
} catch {
    $bad = $true
    # Report stable stage codes, never leak actual local file paths into JSON.
    Write-Host ("Benchmark setup failed ({0}): {1}" -f $stage, $_.Exception.Message)
    foreach ($mode in $Modes) {
        if ($mode -notin @($results | ForEach-Object { $_.mode })) {
            $reason = ('SETUP_' + $stage.ToUpperInvariant())
            $results += [ordered]@{ mode = $mode; exit_code = 2; completed = $false
                metrics = [ordered]@{ mode = $mode; completed = $false; rejected_reasons = @($reason); playback_submission_target_met = $false }
                rejected_reasons = @($reason); errors = @() }
        }
    }
} finally {
    if ($sdk) { Remove-ProbeTemp (Split-Path -Parent $sdk) }
    if ($lease) { $lease.Dispose() }
}
$report = [ordered]@{
    schema = 2; build = $build; ffmpeg = $lock.version
    os_version = [Environment]::OSVersion.VersionString; logical_cpu_count = [Environment]::ProcessorCount
    gpu = $gpu; requested_seconds = $Seconds; effective_seconds = $effective; requested_timer = $Timer
    allow_vfr = $AllowVfr.IsPresent; allow_short = $AllowShort.IsPresent
    input = $inputInfo; results = $results
}
$name = 'benchmark-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [guid]::NewGuid().ToString('N').Substring(0,8) + '.json'
$report | ConvertTo-Json -Depth 12 | Set-Content -LiteralPath (Join-Path $PSScriptRoot $name) -Encoding UTF8
Write-Host "Share only this report: $name"
if ($bad) { exit 2 }
exit 0
