[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$VideoA,
    [Parameter(Mandatory)][string]$VideoB,
    [ValidateRange(1,600)][int]$Seconds = 60,
    [ValidateSet('sw','hw','render','play')][string[]]$Modes = @('sw','hw','render','play'),
    [ValidateSet('highres','legacy')][string]$Timer = 'highres',
    [string]$FfmpegArchive,
    [switch]$Preview
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'probe-support.ps1')
$sdk = $null; $lease = $null; $build = $null; $lock = $null
$gpu = @(); $results = @(); $inputA = $null; $inputB = $null; $bad = $false
$stage = 'input_validation'
try {
    if (-not [Environment]::Is64BitOperatingSystem) { throw 'Windows x64 required.' }
    $a = (Resolve-Path -LiteralPath $VideoA).Path
    $b = (Resolve-Path -LiteralPath $VideoB).Path
    if (-not (Test-Path -LiteralPath $a -PathType Leaf) -or -not (Test-Path -LiteralPath $b -PathType Leaf)) { throw 'Both inputs must be local files.' }
    $stage = 'build_verification'
    $exe = Join-Path $PSScriptRoot 'pixelscope_dual_video_probe.exe'
    $build = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'build-info.json') -Raw | ConvertFrom-Json
    if ((Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash -ne $build.dual_exe_sha256) { throw 'Dual probe EXE SHA-256 mismatch.' }
    $lock = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'ffmpeg-lock.json') -Raw | ConvertFrom-Json
    if ($build.ffmpeg_sha256 -ne $lock.sha256) { throw 'EXE and FFmpeg lock mismatch.' }
    $stage = 'ffmpeg_provisioning'
    $cache = Join-Path $PSScriptRoot 'ffmpeg-cache'
    $lease = Enter-ProbeCache $cache
    $sdk = & (Join-Path $PSScriptRoot 'prepare-ffmpeg.ps1') -Destination $cache -ArchivePath $FfmpegArchive
    $bin = Join-Path $sdk 'bin'
    $probe = Join-Path $bin 'pixelscope_dual_video_probe.exe'
    Copy-Item -LiteralPath $exe -Destination $probe
    $stage = 'input_preflight'
    $ffprobe = Join-Path $bin 'ffprobe.exe'
    $inputA = Get-ProbeInput $ffprobe $a $Seconds
    $inputB = Get-ProbeInput $ffprobe $b $Seconds
    try { $gpu = @(Get-CimInstance -ClassName Win32_VideoController | Select-Object Name,DriverVersion,CurrentRefreshRate) }
    catch { Write-Warning 'GPU inventory unavailable.' }
    $stage = 'mode_execution'
    $output = if ($Preview) { 'preview' } else { 'native' }
    foreach ($mode in $Modes) {
        $reasons = @()
        foreach ($reason in @(Get-ProbeReasons $inputA $mode $Seconds $false)) { $reasons += "A:$reason" }
        foreach ($reason in @(Get-ProbeReasons $inputB $mode $Seconds $false)) { $reasons += "B:$reason" }
        if ($inputA.width -ne $inputB.width -or $inputA.height -ne $inputB.height) { $reasons += 'PAIR_DIMENSIONS_MISMATCH' }
        # Native decoded PTS and guessed rate are authoritative; packet stats advisory.
        $metrics = $null; $errors = @(); $exitCode = 2; $ok = $false
        if ($reasons.Count -gt 0) {
            if ($inputA.packet_timing.violation_count -gt 0) { $reasons += 'A:NON_CFR_PACKET_PTS_CANDIDATE' }
            if ($inputB.packet_timing.violation_count -gt 0) { $reasons += 'B:NON_CFR_PACKET_PTS_CANDIDATE' }
        } else {
            Write-Host "Running dual $mode ($output) for $Seconds media seconds..."
            $stdout = Join-Path (Split-Path -Parent $sdk) "dual-$mode-out.txt"
            $stderr = Join-Path (Split-Path -Parent $sdk) "dual-$mode-err.txt"
            try {
                $argsForProbe = @(('"' + $a + '"'), ('"' + $b + '"'), $mode, "$Seconds", $Timer, $output)
                $p = Start-Process -FilePath $probe -ArgumentList $argsForProbe -WorkingDirectory $bin -NoNewWindow -Wait -PassThru -RedirectStandardOutput $stdout -RedirectStandardError $stderr
                $exitCode = $p.ExitCode
                try { $metrics = Get-Content -LiteralPath $stdout -Raw | ConvertFrom-Json } catch {}
                $errors = @(Get-Content -LiteralPath $stderr | Where-Object {
                    $_ -match '^(probe failed: [A-Za-z0-9_ ().:/-]+|[A-Za-z0-9_ ()/-]+ (HRESULT=0x[0-9a-fA-F]+|FFmpeg error=-?\d+))$'
                })
                $ok = ($exitCode -eq 0 -and $null -ne $metrics -and $metrics.completed -eq $true -and $metrics.mode -eq $mode)
                if ($null -ne $metrics) {
                    $reasons = @($metrics.rejected_reasons | Where-Object { $_ })
                    foreach ($reason in @($metrics.input_a.rejected_reasons | Where-Object { $_ })) { $reasons += "A:$reason" }
                    foreach ($reason in @($metrics.input_b.rejected_reasons | Where-Object { $_ })) { $reasons += "B:$reason" }
                }
                if (-not $ok -and $reasons.Count -eq 0) { $reasons = @('NATIVE_PROCESS_FAILED_OR_INCOMPLETE') }
            } catch { $reasons = @('NATIVE_PROCESS_LAUNCH_OR_REPORT_FAILED') }
        }
        if ($null -eq $metrics) { $metrics = [ordered]@{ mode=$mode; completed=$false; rejected_reasons=$reasons; dual_playback_submission_target_met=$false } }
        if (-not $ok) { $bad = $true }
        $results += [ordered]@{ mode=$mode; exit_code=$exitCode; completed=$ok; metrics=$metrics; rejected_reasons=$reasons; errors=$errors }
        Write-Host ("{0}: exit={1}; completed={2}; pairs={3}; present_fps={4}" -f $mode,$exitCode,$ok,$metrics.paired,$metrics.accepted_present_fps)
        foreach ($reason in $reasons) { Write-Host "  Rejected: $reason" }
        foreach ($err in $errors) { Write-Host "  $err" }
    }
} catch {
    $bad = $true
    Write-Host ("Dual setup failed ({0}): {1}" -f $stage,$_.Exception.Message)
    foreach ($mode in $Modes) {
        if ($mode -notin @($results | ForEach-Object { $_.mode })) {
            $reason = 'SETUP_' + $stage.ToUpperInvariant()
            $results += [ordered]@{ mode=$mode; exit_code=2; completed=$false
                metrics=[ordered]@{mode=$mode;completed=$false;rejected_reasons=@($reason);dual_playback_submission_target_met=$false}
                rejected_reasons=@($reason);errors=@() }
        }
    }
} finally {
    if ($sdk) { Remove-ProbeTemp (Split-Path -Parent $sdk) }
    if ($lease) { $lease.Dispose() }
}
$report = [ordered]@{
    schema=1; kind='dual'; build=$build; ffmpeg=$lock.version
    os_version=[Environment]::OSVersion.VersionString; logical_cpu_count=[Environment]::ProcessorCount
    gpu=$gpu; requested_seconds=$Seconds; requested_timer=$Timer; preview=$Preview.IsPresent
    pairing='normalized_first_pts_same_ordinal_user_confirmed_origin'; input_a=$inputA; input_b=$inputB; results=$results
}
$name = 'dual-benchmark-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [guid]::NewGuid().ToString('N').Substring(0,8) + '.json'
$report | ConvertTo-Json -Depth 14 | Set-Content -LiteralPath (Join-Path $PSScriptRoot $name) -Encoding UTF8
Write-Host "Share only this report: $name"
if ($bad) { exit 2 }
exit 0
