# Shared owner-test helpers. No raw FFmpeg logs or local paths in shareable JSON.
function Remove-ProbeTemp([string]$Path) {
    if (-not $Path) { return }
    try {
        if (Test-Path -LiteralPath $Path) { Remove-Item -LiteralPath $Path -Recurse -Force -ErrorAction Stop }
    } catch {
        Write-Warning 'Temporary probe cleanup failed; will retry next run.'
    }
}
function Enter-ProbeCache([string]$Cache) {
    New-Item -ItemType Directory -Path $Cache -Force | Out-Null
    # Exclusive OS file handle survives neither a crash nor a reboot. Never delete
    # another run's SDK; every packaged entry point holds this lease throughout.
    $lease = [IO.File]::Open((Join-Path $Cache '.probe-lease'), 'OpenOrCreate', 'ReadWrite', 'None')
    try {
        foreach ($dir in @(Get-ChildItem -LiteralPath $Cache -Directory)) {
            if ($dir.Name -match '^sdk-[0-9a-fA-F-]{36}$' -and
                -not ($dir.Attributes -band [IO.FileAttributes]::ReparsePoint) -and
                $dir.LastWriteTimeUtc -lt [DateTime]::UtcNow.AddDays(-1)) {
                Remove-ProbeTemp $dir.FullName
            }
        }
        return $lease
    } catch { $lease.Dispose(); throw }
}
function Get-ProbeNumber($Value) {
    $n = 0.0
    if ([double]::TryParse([string]$Value, [Globalization.NumberStyles]::Float,
            [Globalization.CultureInfo]::InvariantCulture, [ref]$n) -and
            -not [double]::IsNaN($n) -and -not [double]::IsInfinity($n)) { return $n }
    return $null
}
function Get-ProbeInput([string]$Ffprobe, [string]$Clip, [int]$Seconds, [bool]$MetadataOnly=$false) {
    # Metadata and a bounded demux-only PTS sample. Packet PTS sorted in
    # presentation order is not a decoded-frame oracle (B frames/edit lists).
    $raw = & $Ffprobe -v error -select_streams v -show_streams -show_format -of json $Clip 2>$null
    if ($LASTEXITCODE -ne 0) { throw 'Input metadata probe failed.' }
    $info = ($raw | Out-String | ConvertFrom-Json)
    $streams = @($info.streams | Where-Object { $_.disposition.attached_pic -ne 1 })
    if ($streams.Count -ne 1) { throw 'Expected exactly one video stream.' }
    $s = $streams[0]
    $duration = Get-ProbeNumber $s.duration
    if ($null -eq $duration) { $duration = Get-ProbeNumber $info.format.duration }
    $fps = $null
    if ($s.r_frame_rate -match '^(\d+)/(\d+)$' -and [double]$Matches[2] -gt 0) {
        $fps = [double]$Matches[1] / [double]$Matches[2]
    }
    $rotation = $null
    $hasMatrix = $false
    foreach ($side in @($s.side_data_list)) {
        if ($side.side_data_type -eq 'Display Matrix') {
            $hasMatrix = $true
            $rotation = Get-ProbeNumber $side.rotation
        }
    }
    if ($null -ne $s.tags.rotate) { $hasMatrix = $true; $rotation = Get-ProbeNumber $s.tags.rotate }
    $m = [ordered]@{
        codec = $s.codec_name; profile = $s.profile; pix_fmt = $s.pix_fmt
        color_transfer = $s.color_transfer; color_primaries = $s.color_primaries
        color_space = $s.color_space; width = $s.width; height = $s.height
        duration_s = $duration; nominal_fps = $fps; rotation_deg = $rotation
        has_display_matrix = $hasMatrix; field_order = $s.field_order
        packet_timing = [ordered]@{ status = 'not_measured'; basis = 'sorted_packet_pts_not_decoded_frames'
            sample_count = 0; missing_pts_count = 0; min_pts_interval_ms = $null; max_pts_interval_ms = $null
            violation_count = 0; violation_packet_indices = @() }
    }
    if ($MetadataOnly) { return $m }
    # Limit the scan to requested time + one second and cap retained output.
    $limit = $Seconds + 1
    $packets = & $Ffprobe -v error -select_streams "$($s.index)" -read_intervals "%+$limit" -show_packets -show_entries packet=pts_time -of csv=p=0 $Clip 2>$null | Select-Object -First 100001
    if ($LASTEXITCODE -eq 0) {
        $pts = @($packets | Select-Object -First 100000 | ForEach-Object { Get-ProbeNumber $_ } | Where-Object { $null -ne $_ } | Sort-Object)
        $t = $m.packet_timing
        $t.status = if (@($packets).Count -gt 100000) { 'truncated' } else { 'sampled' }
        $t.sample_count = $pts.Count
        $t.missing_pts_count = [Math]::Min(@($packets).Count,100000) - $pts.Count
        for ($i = 1; $i -lt $pts.Count; $i++) {
            $gap = 1000 * ($pts[$i] - $pts[$i-1])
            if ($null -eq $t.min_pts_interval_ms -or $gap -lt $t.min_pts_interval_ms) { $t.min_pts_interval_ms = $gap }
            if ($null -eq $t.max_pts_interval_ms -or $gap -gt $t.max_pts_interval_ms) { $t.max_pts_interval_ms = $gap }
            if ($gap -le 0 -or ($fps -gt 0 -and ([Math]::Abs($gap * $fps / 1000 - 1) -gt 0.15 -or
                [Math]::Abs(($pts[$i] - $pts[0]) * $fps - $i) -gt 0.15))) {
                $t.violation_count++
                if ($t.violation_packet_indices.Count -lt 256) { $t.violation_packet_indices += $i }
            }
        }
    } else { $m.packet_timing.status = 'failed' }
    return $m
}
function Get-ProbeReasons($InputInfo, [string]$Mode, [int]$Seconds, [bool]$AllowVfr) {
    $m = $InputInfo
    if ($m.codec -notin @('h264','hevc')) { 'UNSUPPORTED_CODEC' }
    if ($m.width -le 0 -or $m.height -le 0 -or $m.width -gt 3840 -or $m.height -gt 2160) { 'UNSUPPORTED_DIMENSIONS' }
    if ($null -ne $m.duration_s -and $m.duration_s -gt 0 -and $m.duration_s + 0.05 -lt $Seconds) { 'INSUFFICIENT_CLIP_DURATION' }
    if ($m.field_order -and $m.field_order -notin @('unknown','progressive')) { 'INTERLACED' }
    if ($Mode -in @('render','play')) {
        if ($m.color_transfer -in @('smpte2084','arib-std-b67')) { 'UNSUPPORTED_HDR_TRANSFER' }
        if ($m.color_space -and $m.color_space -notin @('unknown','bt709','unspecified')) { 'UNSUPPORTED_COLOR_MATRIX' }
        if ($m.color_primaries -and $m.color_primaries -notin @('unknown','bt709','unspecified')) { 'UNSUPPORTED_COLOR_PRIMARIES' }
        if ($m.has_display_matrix) { 'UNSUPPORTED_DISPLAY_MATRIX' }
    }
    # Packet timing is advisory; only the decoded timeline can establish CFR.
}
