[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Output,
    [ValidateSet('uhd','fhd')][string]$Resolution = 'uhd',
    [ValidateRange(1,600)][int]$Seconds = 65,
    [ValidateSet('libopenh264','h264_nvenc','hevc_nvenc')][string]$Encoder = 'libopenh264',
    [string]$FfmpegArchive
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'probe-support.ps1')
$out = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Output)
if ([IO.Path]::GetExtension($out) -ne '.mp4') { throw 'Output must have an .mp4 extension.' }
if (Test-Path -LiteralPath $out) { throw 'Output already exists; refusing to overwrite.' }
$parent = Split-Path -Parent $out
if (-not (Test-Path -LiteralPath $parent -PathType Container)) { throw 'Output folder must exist.' }
$width = if ($Resolution -eq 'uhd') { 3840 } else { 1920 }
$height = if ($Resolution -eq 'uhd') { 2160 } else { 1080 }
$bitrate = if ($Resolution -eq 'uhd') { '20M' } else { '8M' }
$expectedCodec = if ($Encoder -eq 'hevc_nvenc') { 'hevc' } else { 'h264' }
$partial = Join-Path $parent ('.probe-' + [guid]::NewGuid() + '.mp4')
$sdk = $null
$lease = $null
try {
    $cache = Join-Path $PSScriptRoot 'ffmpeg-cache'
    $lease = Enter-ProbeCache $cache
    $sdk = & (Join-Path $PSScriptRoot 'prepare-ffmpeg.ps1') -Destination $cache -ArchivePath $FfmpegArchive
    $ffmpeg = Join-Path $sdk 'bin/ffmpeg.exe'
    $ffprobe = Join-Path $sdk 'bin/ffprobe.exe'
    Write-Host "Generating synthetic ${width}x${height} 30fps SDR ($Encoder)..."
    & $ffmpeg -hide_banner -loglevel error -n -f lavfi -i "testsrc2=size=${width}x${height}:rate=30" `
        -t "$Seconds" -an -c:v $Encoder -b:v $bitrate -g 60 -pix_fmt yuv420p `
        -colorspace bt709 -color_primaries bt709 -color_trc bt709 -color_range tv $partial
    if ($LASTEXITCODE -ne 0) { throw 'Synthetic encode failed; try the CPU libopenh264 encoder or check GPU encoder support.' }
    $metadata = & $ffprobe -v error -select_streams v:0 -show_entries stream=codec_name,width,height,r_frame_rate,duration -of json $partial
    if ($LASTEXITCODE -ne 0) { throw 'Synthetic video verification failed.' }
    $stream = ($metadata | Out-String | ConvertFrom-Json).streams[0]
    if ($stream.width -ne $width -or $stream.height -ne $height -or
        $stream.r_frame_rate -ne '30/1' -or $stream.codec_name -ne $expectedCodec -or
        [double]::Parse($stream.duration, [Globalization.CultureInfo]::InvariantCulture) -lt ($Seconds - 0.05)) {
        throw 'Synthetic video metadata does not match the requested contract.'
    }
    Move-Item -LiteralPath $partial -Destination $out
    Write-Host 'Synthetic video ready (not a substitute for a real camera clip).'
} finally {
    Remove-ProbeTemp $partial
    if ($sdk) { Remove-ProbeTemp (Split-Path -Parent $sdk) }
    if ($lease) { $lease.Dispose() }
}
exit 0
