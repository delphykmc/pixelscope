[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateCount(1,4)][string[]]$Videos,
    [ValidateRange(1,600)][int]$Seconds=10,
    [ValidateSet('sw','render')][string]$Mode='render',
    [string]$FfmpegArchive,
    [switch]$Preview,
    [switch]$CancelOpen,
    [switch]$Eager,
    [string]$Python = "python.exe"
)
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'probe-support.ps1')
$sdk=$null; $lease=$null; $build=$null; $lock=$null; $metrics=$null
$provision=$null; $preflight=$null
$paths=@(); $inputs=@(); $reasons=@(); $exitCode=2; $stage='input_validation'
try {
    foreach ($video in $Videos) {
        $path=(Resolve-Path -LiteralPath $video).Path
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw 'Inputs must be files.' }
        $paths += $path
    }
    $stage='python_verification'
    $pythonExe=(Get-Command $Python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
    & $pythonExe -c 'import sys,struct,PySide6; assert sys.version_info[:2]==(3,10) and struct.calcsize(''P'')==8 and PySide6.__version__==''6.4.2'''
    if ($LASTEXITCODE -ne 0) { throw 'Python 3.10 x64 and PySide6 6.4.2 required (use existing Pixelscope environment).' }
    $stage='build_verification'
    $script=Join-Path $PSScriptRoot 'qt_host_probe.py'
    $ctypes=Join-Path $PSScriptRoot 'bridge_ctypes_smoke.py'
    $dll=Join-Path $PSScriptRoot 'pixelscope_video_bridge.dll'
    $build=Get-Content -LiteralPath (Join-Path $PSScriptRoot 'build-info.json') -Raw | ConvertFrom-Json
    $lock=Get-Content -LiteralPath (Join-Path $PSScriptRoot 'ffmpeg-lock.json') -Raw | ConvertFrom-Json
    if ((Get-FileHash -LiteralPath $script -Algorithm SHA256).Hash -ne $build.qt_host_sha256 -or (Get-FileHash -LiteralPath $ctypes -Algorithm SHA256).Hash -ne $build.qt_ctypes_sha256 -or $build.ffmpeg_sha256 -ne $lock.sha256 -or (Get-FileHash -LiteralPath $dll -Algorithm SHA256).Hash -ne $build.bridge_dll_sha256) {
        throw 'Qt host, DLL, or FFmpeg lock hash mismatch.'
    }
    $stage='ffmpeg_provisioning'
    $provision=[Diagnostics.Stopwatch]::StartNew()
    $cache=Join-Path $PSScriptRoot 'ffmpeg-cache'
    $lease=Enter-ProbeCache $cache
    $sdk=& (Join-Path $PSScriptRoot 'prepare-ffmpeg.ps1') -Destination $cache -ArchivePath $FfmpegArchive
    $bin=Join-Path $sdk 'bin'
    Copy-Item -LiteralPath $dll -Destination $bin
    $provision.Stop()
    $preflight=[Diagnostics.Stopwatch]::StartNew()
    $stage='preflight'
    $ffprobe=Join-Path $bin 'ffprobe.exe'
    for ($i=0;$i -lt $paths.Count;$i++) {
        try { $inputs += ,(Get-ProbeInput $ffprobe $paths[$i] $Seconds (-not [bool]$Eager)) }
        catch { $inputs += ,$null; $reasons += "input${i}:METADATA_PROBE_FAILED" }
    }
    for ($i=0;$i -lt $inputs.Count;$i++) {
        if ($null -eq $inputs[$i]) { continue }
        foreach ($reason in @(Get-ProbeReasons $inputs[$i] $Mode $Seconds $false)) { $reasons += "input${i}:$reason" }
        if ($null -ne $inputs[0] -and ($inputs[$i].width -ne $inputs[0].width -or $inputs[$i].height -ne $inputs[0].height)) { $reasons += "input${i}:NAV_DIMENSIONS_MISMATCH" }
    }
    $preflight.Stop()
    if ($reasons.Count -eq 0) {
        $stage='qt_host'
        Write-Host "Qt host: $($paths.Count) stream(s), $Seconds seconds; single open/play/close (or CancelOpen)."
        $stdout=Join-Path (Split-Path -Parent $sdk) 'qt-out.txt'
        $stderr=Join-Path (Split-Path -Parent $sdk) 'qt-err.txt'
        $dllPath=Join-Path $bin 'pixelscope_video_bridge.dll'
        $argsForProbe=@('-B',('"' + $script + '"'),'--dll',('"' + $dllPath + '"'),'--mode',$Mode,'--seconds',"$Seconds")
        if ($Preview) { $argsForProbe += '--preview' }
        if ($Eager) { $argsForProbe += '--eager' }
        if ($CancelOpen) { $argsForProbe += '--cancel-open' }
        $argsForProbe += @($paths | ForEach-Object {'"'+$_+'"'})
        $p=Start-Process -FilePath $pythonExe -ArgumentList $argsForProbe -WorkingDirectory $bin -NoNewWindow -PassThru -RedirectStandardOutput $stdout -RedirectStandardError $stderr
        # External watchdog bounds a hung driver/demux or cooperative teardown.
        $timeoutMs = [int]((2*$Seconds+180)*1000)
        if (-not $p.WaitForExit($timeoutMs)) {
            try { $p.Kill(); $p.WaitForExit(10000) | Out-Null } catch { Write-Host "Qt watchdog cleanup: $($_.Exception.Message)" }
            $reasons += 'NATIVE_PROCESS_TIMEOUT'
            throw 'Qt host watchdog expired.'
        }
        $exitCode=$p.ExitCode
        try { $metrics=Get-Content -LiteralPath $stdout -Raw | ConvertFrom-Json } catch { $metrics=$null }
        if ($null -ne $metrics) {
            $reasons=@($metrics.rejected_reasons | Where-Object { $_ })
            if ($metrics.completed -ne $true -or $metrics.submitted -ne $metrics.completions -or $metrics.stream_count -ne $paths.Count -or $metrics.mode -ne $Mode -or $metrics.seconds -ne $Seconds -or $metrics.preview -ne [bool]$Preview -or $metrics.cancel_open -ne [bool]$CancelOpen -or $metrics.progressive -ne (-not [bool]$Eager) -or (-not $CancelOpen -and ($metrics.first_frame_ms -eq $null -or $metrics.close_ms -eq $null -or $metrics.shutdown_ms -eq $null)) -or ($CancelOpen -and ($metrics.cancel_ms -eq $null -or $metrics.open_outcome -notin @(0,4)))) {
                if ($reasons.Count -eq 0) { $reasons+= 'NATIVE_PROCESS_FAILED_OR_INCOMPLETE' }
                $exitCode=2
            }
        } else { $reasons+= 'NATIVE_PROCESS_REPORT_FAILED'; $exitCode=2 }
    }
} catch {
    Write-Host ("Qt host failed ({0}): {1}" -f $stage,$_.Exception.Message)
    $reasons+=('SETUP_'+$stage.ToUpperInvariant());$exitCode=2
} finally {
    if ($sdk) { Remove-ProbeTemp (Split-Path -Parent $sdk) }
    if ($lease) { $lease.Dispose() }
}
if ($null -eq $metrics) { $metrics=[ordered]@{completed=$false;mode=$Mode;rejected_reasons=$reasons;stream_count=$Videos.Count} }
$report=[ordered]@{schema=1;kind='qt-host';build=$build;ffmpeg=$lock.version;stream_count=$Videos.Count;seconds=$Seconds;inputs=$inputs;provision_ms=$(if ($provision) {$provision.Elapsed.TotalMilliseconds} else {$null});preflight_ms=$(if ($preflight) {$preflight.Elapsed.TotalMilliseconds} else {$null});metrics=$metrics;rejected_reasons=$reasons;exit_code=$exitCode}
$name='qt-host-benchmark-'+(Get-Date -Format 'yyyyMMdd-HHmmss')+'-'+[guid]::NewGuid().ToString('N').Substring(0,8)+'.json'
$report | ConvertTo-Json -Depth 14 | Set-Content -LiteralPath (Join-Path $PSScriptRoot $name) -Encoding UTF8
Write-Host ("completed={0}; submitted={1}; completions={2}; submit_max_ms={3}; heartbeat_max_ms={4}; resize_verified={5}" -f $metrics.completed,$metrics.submitted,$metrics.completions,$metrics.submit_max_ms,$metrics.heartbeat_max_ms,$metrics.resize_verified)
Write-Host ("open_ms={0}; first_frame_ms={1}; close_ms={2}; shutdown_ms={3}; cancel_ms={4}; cancel_verified={5}; cancel_active_open={6}; open_outcome={7}" -f $metrics.open_ms,$metrics.first_frame_ms,$metrics.close_ms,$metrics.shutdown_ms,$metrics.cancel_ms,$metrics.cancel_verified,$metrics.cancel_active_open,$metrics.open_outcome)
Write-Host ("play_sets={0}; play_present_fps={1}; play_dropped={2}; playback_target_met={3}; queue_peak={4}" -f $metrics.play_sets,$metrics.play_present_fps,$metrics.play_dropped,$metrics.playback_target_met,$metrics.queue_peak_sets)
Write-Host ("heartbeat phase max ms: opening={0}; first_frame={1}; playing={2}; closing={3}; shutdown={4}; cancel={5}" -f $metrics.heartbeat.opening.max_ms,$metrics.heartbeat.first_frame.max_ms,$metrics.heartbeat.playback.max_ms,$metrics.heartbeat.closing.max_ms,$metrics.heartbeat.shutdown.max_ms,$metrics.heartbeat.cancel_open.max_ms)
Write-Host ("progressive={0}; verified_at_open={1}; verified_at_first_frame={2}; expected_sets={3}; startup_target_met={4}; preflight_ms={5}" -f $metrics.progressive,$metrics.verified_at_open,$metrics.verified_at_first_frame,$metrics.expected_sets,$metrics.startup_target_met,$report.preflight_ms)
foreach ($reason in $reasons) { Write-Host "  Rejected: $reason" }
Write-Host "Share only this report: $name"
if ($exitCode -ne 0) {exit 2}
exit 0
