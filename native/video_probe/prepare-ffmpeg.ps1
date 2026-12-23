# Provision the exact third-party archive into a fresh directory, with no system
# installation. Return only the extracted SDK path on the success stream.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Destination,
    [string]$ArchivePath,
    [switch]$VerifyPublisherChecksum
)

$ErrorActionPreference = 'Stop'
$lock = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'ffmpeg-lock.json') -Raw | ConvertFrom-Json
$destinationDir = (New-Item -ItemType Directory -Path $Destination -Force).FullName
if ($VerifyPublisherChecksum) {
    $checksumFile = Join-Path $destinationDir 'publisher-checksums.sha256'
    Invoke-WebRequest -Uri $lock.checksums_url -OutFile $checksumFile -UseBasicParsing
    $matches = @(Get-Content -LiteralPath $checksumFile | Where-Object {
        $_ -match ('^[0-9a-fA-F]{64}\s+\*?' + [regex]::Escape($lock.archive) + '$')
    })
    if ($matches.Count -ne 1 -or ($matches[0] -split '\s+')[0] -ne $lock.sha256) {
        throw 'Pinned FFmpeg checksum does not match the publisher checksum.'
    }
}
if (-not $ArchivePath) {
    $ArchivePath = Join-Path $destinationDir $lock.archive
    if (-not (Test-Path -LiteralPath $ArchivePath -PathType Leaf)) {
        $partial = Join-Path $destinationDir ("download-" + [guid]::NewGuid() + ".zip")
        Write-Host "Downloading pinned FFmpeg LGPL shared SDK (one time)..."
        try {
            Invoke-WebRequest -Uri $lock.url -OutFile $partial -UseBasicParsing
            if ((Get-FileHash -LiteralPath $partial -Algorithm SHA256).Hash -ne $lock.sha256) {
                throw 'FFmpeg archive SHA-256 mismatch.'
            }
            Move-Item -LiteralPath $partial -Destination $ArchivePath
        } finally {
            if (Test-Path -LiteralPath $partial) { Remove-Item -LiteralPath $partial }
        }
    }
}
$archive = (Resolve-Path -LiteralPath $ArchivePath).Path
if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $lock.sha256) {
    throw 'FFmpeg archive SHA-256 mismatch. Supply the exact pinned archive; no fallback.'
}
$extract = Join-Path $destinationDir ("sdk-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $extract | Out-Null
try {
    Expand-Archive -LiteralPath $archive -DestinationPath $extract
    $roots = @(Get-ChildItem -LiteralPath $extract -Directory)
    if ($roots.Count -ne 1) { throw 'Unexpected FFmpeg archive structure.' }
    $sdk = $roots[0].FullName
    foreach ($file in @('include/libavcodec/avcodec.h', 'include/libavutil/hwcontext_d3d11va.h',
                       'lib/avcodec.lib', 'lib/avformat.lib', 'lib/avutil.lib',
                       'bin/ffmpeg.exe', 'bin/avcodec-62.dll', 'bin/avformat-62.dll', 'bin/avutil-60.dll')) {
        if (-not (Test-Path -LiteralPath (Join-Path $sdk $file) -PathType Leaf)) {
            throw "Pinned FFmpeg archive missing required member: $file"
        }
    }
    Write-Output $sdk
} catch {
    Remove-Item -LiteralPath $extract -Recurse -Force
    throw
}
