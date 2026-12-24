[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateCount(1,4)][string[]]$Videos,
    [ValidateRange(1,600)][int]$Seconds = 60,
    [ValidateSet('sw','hw','render','play')][string[]]$Modes = @('sw','hw','render','play'),
    [ValidateSet('highres','legacy')][string]$Timer = 'highres',
    [ValidateRange(0,3)][int]$QueueDepth = 2,
    [string]$FfmpegArchive,
    [switch]$Preview
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'probe-support.ps1')
$sdk=$null; $lease=$null; $build=$null; $lock=$null
$gpu=@(); $results=@(); $inputs=@(); $paths=@(); $bad=$false; $stage='input_validation'
$output=if ($Preview) {'preview'} else {'native'}
try {
    if (-not [Environment]::Is64BitOperatingSystem) { throw 'Windows x64 required.' }
    foreach ($video in $Videos) {
        $path=(Resolve-Path -LiteralPath $video).Path
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw 'Inputs must be files.' }
        $paths += $path
    }
    $stage='build_verification'
    $exe=Join-Path $PSScriptRoot 'pixelscope_nstream_video_probe.exe'
    $build=Get-Content -LiteralPath (Join-Path $PSScriptRoot 'build-info.json') -Raw | ConvertFrom-Json
    $lock=Get-Content -LiteralPath (Join-Path $PSScriptRoot 'ffmpeg-lock.json') -Raw | ConvertFrom-Json
    if ((Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash -ne $build.nstream_exe_sha256 -or $build.ffmpeg_sha256 -ne $lock.sha256) {
        throw 'EXE or FFmpeg lock hash mismatch.'
    }
    $stage='ffmpeg_provisioning'
    $cache=Join-Path $PSScriptRoot 'ffmpeg-cache'
    $lease=Enter-ProbeCache $cache
    $sdk=& (Join-Path $PSScriptRoot 'prepare-ffmpeg.ps1') -Destination $cache -ArchivePath $FfmpegArchive
    $bin=Join-Path $sdk 'bin'
    $probe=Join-Path $bin 'pixelscope_nstream_video_probe.exe'
    Copy-Item -LiteralPath $exe -Destination $probe
    $stage='input_preflight'
    $ffprobe=Join-Path $bin 'ffprobe.exe'
    $preflightErrors=@()
    for ($i=0;$i -lt $paths.Count;$i++) {
        try { $inputs += ,(Get-ProbeInput $ffprobe $paths[$i] $Seconds) }
        catch { $inputs += ,$null; $preflightErrors += "input${i}:METADATA_PROBE_FAILED" }
    }
    try { $gpu=@(Get-CimInstance -ClassName Win32_VideoController | Select-Object Name,DriverVersion,CurrentRefreshRate) }
    catch { Write-Warning 'GPU inventory unavailable.' }
    $stage='mode_execution'
    foreach ($mode in $Modes) {
        $reasons=@($preflightErrors); $metrics=$null; $exitCode=2; $ok=$false
        for ($i=0;$i -lt $inputs.Count;$i++) {
            if ($null -eq $inputs[$i]) { continue }
            foreach ($reason in @(Get-ProbeReasons $inputs[$i] $mode $Seconds $false)) { $reasons += "input${i}:$reason" }
            if ($null -ne $inputs[0] -and ($inputs[$i].width -ne $inputs[0].width -or $inputs[$i].height -ne $inputs[0].height)) {
                $reasons += "input${i}:NSTREAM_DIMENSIONS_MISMATCH"
            }
        }
        if ($reasons.Count -gt 0) {
            for ($i=0;$i -lt $inputs.Count;$i++) {
                if ($inputs[$i].packet_timing.violation_count -gt 0) { $reasons += "input${i}:NON_CFR_PACKET_PTS_CANDIDATE" }
            }
        } else {
            Write-Host "Running $($paths.Count)-stream $mode ($output, queue=$QueueDepth), $Seconds media seconds..."
            $stdout=Join-Path (Split-Path -Parent $sdk) "nstream-$mode-out.txt"
            $stderr=Join-Path (Split-Path -Parent $sdk) "nstream-$mode-err.txt"
            try {
                $argsForProbe=@($mode,"$Seconds",$Timer,$output,"--queue=$QueueDepth") + @($paths | ForEach-Object { '"' + $_ + '"' })
                $p=Start-Process -FilePath $probe -ArgumentList $argsForProbe -WorkingDirectory $bin -NoNewWindow -Wait -PassThru -RedirectStandardOutput $stdout -RedirectStandardError $stderr
                $exitCode=$p.ExitCode
                $metrics=Get-Content -LiteralPath $stdout -Raw | ConvertFrom-Json
                $ok=($exitCode -eq 0 -and $metrics.completed -eq $true -and $metrics.mode -eq $mode -and $metrics.stream_count -eq $paths.Count -and $metrics.queue_depth -eq $QueueDepth)
                $reasons=@($metrics.rejected_reasons | Where-Object { $_ })
                foreach ($inputMetric in @($metrics.inputs)) {
                    foreach ($reason in @($inputMetric.rejected_reasons | Where-Object { $_ })) { $reasons += "input$($inputMetric.index):$reason" }
                }
                if (-not $ok -and $reasons.Count -eq 0) { $reasons=@('NATIVE_PROCESS_FAILED_OR_INCOMPLETE') }
            } catch { $reasons=@('NATIVE_PROCESS_LAUNCH_OR_REPORT_FAILED') }
        }
        if ($null -eq $metrics) {
            $metrics=[ordered]@{mode=$mode;completed=$false;rejected_reasons=$reasons;stream_count=$Videos.Count}
        }
        if (-not $ok) { $bad=$true }
        $results += [ordered]@{mode=$mode;exit_code=$exitCode;completed=$ok;metrics=$metrics;rejected_reasons=$reasons}
        $fps=if ($metrics.present_applicable) {$metrics.accepted_present_fps} else {'N/A'}
        $gate=if ($metrics.playback_target_applicable) {$metrics.nstream_playback_submission_target_met} else {'N/A'}
        Write-Host ("{0}: completed={1}; sets={2}; present_fps={3}; dropped={4}; native_target={5}" -f $mode,$ok,$metrics.matched_sets,$fps,$metrics.late_dropped_sets,$gate)
        foreach ($reason in $reasons) { Write-Host "  Rejected: $reason" }
        foreach ($reason in @($metrics.target_failure_reasons | Where-Object { $_ })) { Write-Host "  Target: $reason" }
        if ($metrics.queue_depth -gt 0) {
            Write-Host ("  Queue: depth={0}; peak={1}; produced={2}; full_waits={3}; empty_waits={4}; prefill_ms={5}; empty_wait_p99_ms={6}" -f $metrics.queue_depth,$metrics.queue_peak_sets,$metrics.produced_sets,$metrics.producer_full_waits,$metrics.consumer_empty_waits,$metrics.prefill_ms,$metrics.consumer_queue_wait_timing.p99_ms)
        }
        if ($metrics.decode_set_timing) {
            Write-Host ("  p99 ms: decode={0}; blit={1}; present={2}; wait={3}; drops before/after wait={4}/{5}" -f $metrics.decode_set_timing.p99_ms,$metrics.blit_submit_timing.p99_ms,$metrics.present_call_timing.p99_ms,$metrics.wait_timing.p99_ms,$metrics.late_dropped_before_wait,$metrics.late_dropped_after_wait)
        }
    }
} catch {
    $bad=$true
    Write-Host ("N-stream setup failed ({0}): {1}" -f $stage,$_.Exception.Message)
    foreach ($mode in $Modes) {
        if ($mode -notin @($results | ForEach-Object {$_.mode})) {
            $reason='SETUP_'+$stage.ToUpperInvariant()
            $results += [ordered]@{mode=$mode;exit_code=2;completed=$false;metrics=[ordered]@{mode=$mode;completed=$false;rejected_reasons=@($reason)};rejected_reasons=@($reason)}
        }
    }
} finally {
    if ($sdk) { Remove-ProbeTemp (Split-Path -Parent $sdk) }
    if ($lease) { $lease.Dispose() }
}
$report=[ordered]@{schema=1;kind='nstream';build=$build;ffmpeg=$lock.version;os_version=[Environment]::OSVersion.VersionString
    logical_cpu_count=[Environment]::ProcessorCount;gpu=$gpu;requested_seconds=$Seconds;requested_timer=$Timer;preview=$Preview.IsPresent
    queue_depth=$QueueDepth;stream_count=$Videos.Count;pairing='normalized_first_pts_same_ordinal_user_confirmed_origin';inputs=$inputs;results=$results}
$name='nstream-benchmark-'+(Get-Date -Format 'yyyyMMdd-HHmmss')+'-'+[guid]::NewGuid().ToString('N').Substring(0,8)+'.json'
$report | ConvertTo-Json -Depth 14 | Set-Content -LiteralPath (Join-Path $PSScriptRoot $name) -Encoding UTF8
Write-Host "Share only this report: $name"
if ($bad) {exit 2}
exit 0
