[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateCount(1,4)][string[]]$Videos,
    [ValidateRange(1,600)][int]$IndexSeconds=10,
    [ValidateSet('sw','hw','render')][string]$Mode='render',
    [string]$FfmpegArchive,
    [switch]$Preview,
    [switch]$Interactive,
    [switch]$Playback,
    [ValidateRange(0,128)][int]$CacheMiB=128,
    [ValidateRange(0,10)][int]$LifecycleCycles=0
)
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'probe-support.ps1')
$sdk=$null; $lease=$null; $build=$null; $lock=$null; $metrics=$null
$paths=@(); $inputs=@(); $reasons=@(); $exitCode=2; $stage='input_validation'
try {
    if (($Interactive -and $Playback) -or ($LifecycleCycles -gt 0 -and ($Interactive -or $Playback))) { throw 'Choose Interactive, Playback, or LifecycleCycles.' }
    if ($Interactive -and $Mode -ne 'render') { throw 'Interactive mode requires render.' }
    foreach ($video in $Videos) {
        $path=(Resolve-Path -LiteralPath $video).Path
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw 'Inputs must be files.' }
        $paths += $path
    }
    $stage='build_verification'
    $exe=Join-Path $PSScriptRoot 'pixelscope_navigation_probe.exe'
    $build=Get-Content -LiteralPath (Join-Path $PSScriptRoot 'build-info.json') -Raw | ConvertFrom-Json
    $lock=Get-Content -LiteralPath (Join-Path $PSScriptRoot 'ffmpeg-lock.json') -Raw | ConvertFrom-Json
    if ((Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash -ne $build.navigation_exe_sha256 -or $build.ffmpeg_sha256 -ne $lock.sha256) {
        throw 'EXE or FFmpeg lock hash mismatch.'
    }
    $stage='ffmpeg_provisioning'
    $cache=Join-Path $PSScriptRoot 'ffmpeg-cache'
    $lease=Enter-ProbeCache $cache
    $sdk=& (Join-Path $PSScriptRoot 'prepare-ffmpeg.ps1') -Destination $cache -ArchivePath $FfmpegArchive
    $bin=Join-Path $sdk 'bin'
    $probe=Join-Path $bin 'pixelscope_navigation_probe.exe'
    Copy-Item -LiteralPath $exe -Destination $probe
    $stage='preflight'
    $ffprobe=Join-Path $bin 'ffprobe.exe'
    for ($i=0;$i -lt $paths.Count;$i++) {
        try { $inputs += ,(Get-ProbeInput $ffprobe $paths[$i] $IndexSeconds) }
        catch { $inputs += ,$null; $reasons += "input${i}:METADATA_PROBE_FAILED" }
    }
    for ($i=0;$i -lt $inputs.Count;$i++) {
        if ($null -eq $inputs[$i]) { continue }
        foreach ($reason in @(Get-ProbeReasons $inputs[$i] $Mode $IndexSeconds $false)) { $reasons += "input${i}:$reason" }
        if ($null -ne $inputs[0] -and ($inputs[$i].width -ne $inputs[0].width -or $inputs[$i].height -ne $inputs[0].height)) { $reasons += "input${i}:NAV_DIMENSIONS_MISMATCH" }
    }
    if ($reasons.Count -eq 0) {
        $stage='navigation'
        $output=if ($Preview) {'preview'} else {'native'}
        $action=if ($Interactive) {'interactive'} elseif ($Playback) {'play'} elseif ($LifecycleCycles -gt 0) {'lifecycle'} else {'auto'}
        Write-Host "Indexing $($paths.Count) stream(s), first $IndexSeconds seconds; then $action navigation..."
        if ($Interactive) { Write-Host 'Space: pause/resume; Left/Right: frame step; PgUp/PgDn: 30 frames; Home/End; Esc: exit.' }
        $stdout=Join-Path (Split-Path -Parent $sdk) 'navigation-out.txt'
        $stderr=Join-Path (Split-Path -Parent $sdk) 'navigation-err.txt'
        $argsForProbe=@($Mode,"$IndexSeconds",$output,$action,"--cache-mib=$CacheMiB")
        if ($LifecycleCycles -gt 0) { $argsForProbe += "--cycles=$LifecycleCycles" }
        $argsForProbe += @($paths | ForEach-Object {'"'+$_+'"'})
        $p=Start-Process -FilePath $probe -ArgumentList $argsForProbe -WorkingDirectory $bin -NoNewWindow -Wait -PassThru -RedirectStandardOutput $stdout -RedirectStandardError $stderr
        $exitCode=$p.ExitCode
        try { $metrics=Get-Content -LiteralPath $stdout -Raw | ConvertFrom-Json } catch { $metrics=$null }
        if ($null -ne $metrics) {
            $reasons=@($metrics.rejected_reasons | Where-Object { $_ })
            foreach ($in in @($metrics.inputs)) { foreach ($reason in @($in.rejected_reasons | Where-Object { $_ })) { $reasons += "input$($in.index):$reason" } }
            if ($metrics.completed -ne $true -or $metrics.stream_count -ne $paths.Count -or $metrics.mode -ne $Mode -or $metrics.cache_budget_mib -ne $CacheMiB -or $metrics.interactive -ne [bool]$Interactive -or $metrics.playback -ne [bool]$Playback -or ($Playback -and $metrics.play_completed -ne $true) -or $metrics.lifecycle -ne ($LifecycleCycles -gt 0) -or ($LifecycleCycles -gt 0 -and ($metrics.lifecycle_verified -ne $true -or $metrics.lifecycle_cycles -ne $LifecycleCycles))) {
                if ($reasons.Count -eq 0) { $reasons+= 'NATIVE_PROCESS_FAILED_OR_INCOMPLETE' }
                $exitCode=2
            }
        } else { $reasons+= 'NATIVE_PROCESS_REPORT_FAILED'; $exitCode=2 }
    }
} catch {
    Write-Host ("Navigation failed ({0}): {1}" -f $stage,$_.Exception.Message)
    $reasons+=('SETUP_'+$stage.ToUpperInvariant());$exitCode=2
} finally {
    if ($sdk) { Remove-ProbeTemp (Split-Path -Parent $sdk) }
    if ($lease) { $lease.Dispose() }
}
if ($null -eq $metrics) { $metrics=[ordered]@{completed=$false;mode=$Mode;rejected_reasons=$reasons;stream_count=$Videos.Count} }
$report=[ordered]@{schema=1;kind='navigation';build=$build;ffmpeg=$lock.version;stream_count=$Videos.Count;index_seconds=$IndexSeconds;inputs=$inputs;metrics=$metrics;rejected_reasons=$reasons;exit_code=$exitCode}
$name='navigation-benchmark-'+(Get-Date -Format 'yyyyMMdd-HHmmss')+'-'+[guid]::NewGuid().ToString('N').Substring(0,8)+'.json'
$report | ConvertTo-Json -Depth 14 | Set-Content -LiteralPath (Join-Path $PSScriptRoot $name) -Encoding UTF8
Write-Host ("completed={0}; indexed={1}; index_ms={2}; accepted={3}; stale={4}; seek_p50_ms={5}; p95_ms={6}; p99_ms={7}" -f $metrics.completed,$metrics.indexed_sets,$metrics.index_ms,$metrics.accepted,$metrics.stale_results,$metrics.seek_latency_p50_ms,$metrics.seek_latency_p95_ms,$metrics.seek_latency_p99_ms)
if ($metrics.completed -eq $true) {
    Write-Host ("cache_hits={0}; cache_peak_bytes={1}; queue_peak={2}; forward_p95_ms={3}; backward_p95_ms={4}; jump_p95_ms={5}" -f $metrics.cache_hits,$metrics.cache_peak_bytes,$metrics.queue_peak_sets,$metrics.forward_step.p95_ms,$metrics.backward_step.p95_ms,$metrics.jump.p95_ms)
    if ($LifecycleCycles -gt 0) { Write-Host ("lifecycle_verified={0}; cycles={1}; failed_open_recovered={2}; close_inflight_verified={3}; stop_max_ms={4}; close_max_ms={5}" -f $metrics.lifecycle_verified,$metrics.lifecycle_cycles,$metrics.failed_open_recovered,$metrics.close_inflight_verified,$metrics.lifecycle_stop_max_ms,$metrics.lifecycle_close_max_ms) }
    if ($Playback) { Write-Host ("play_sets={0}; play_present_fps={1}; play_dropped={2}; playback_target_met={3}" -f $metrics.play_sets,$metrics.play_present_fps,$metrics.play_dropped,$metrics.playback_target_met) }
}
foreach ($reason in $reasons) { Write-Host "  Rejected: $reason" }
Write-Host "Share only this report: $name"
if ($exitCode -ne 0) {exit 2}
exit 0
