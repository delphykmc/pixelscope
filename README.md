# V02d — isolated native video performance probe (Issue #265)

ChatGPT-assisted implementation. Stacked on PR #267 at
`f00b79fa8fe5409c28d322b9a9d638fc58c3db91`. No changes to the existing
Python playback path, UI, analysis, public interfaces, production packaging or Handoff.
This is an experiment, not a supported PixelScope video engine. No stage
merge until owner Windows validation and a subsequent integration decision.

## Narrow scope

Prove **one local 3840×2160 progressive SDR H.264 or HEVC video at 30 or
29.97 fps for at least 60 seconds**. MP4 is the owner test container.
The decoder accepts other FFmpeg-readable local containers for the same
codec/timing contract, but no other container is qualified. No network I/O
or URLs are supported acceptance inputs. No audio, seek, A/B, Python DLL,
analysis, or production packaging. No software fallback in hardware modes: fail visibly.
A single owning thread drives FFmpeg demux/decode, D3D11 video processing
and DXGI Present. One decoded AVFrame at a time; codec-managed surfaces and
two swap buffers; no application frame queue or CPU texture transfer.
FFmpeg creates the D3D11VA device; rendering uses that same device and its
immediate context, including the decoded array slice. GPU conversion is
NV12 or P010 to BGRA8, at source resolution, with DXGI scaling to a
fixed smaller window. This is **display-only**, not a source-pixel or
HDR fidelity claim. Unspecified SDR matrix/range are assumed BT.709/limited;
other explicit matrices and HDR transfer functions are rejected in render modes.
No disk cache, image materialization, or per-frame logging.

The PTS sequence is checked against the guessed CFR rate (±15% interval
tolerance per interval and cumulative, to allow timestamp quantization); missing/discontinuous timing,
interlacing, changing resolution and unsupported hardware are rejected.
The first actual PTS establishes time zero; an absolute monotonic clock
schedules each frame. Late frames are counted and skipped, not repeated.
Space toggles pause and Escape/Close exits cooperatively between native
calls; blocked input/driver operations cannot be interrupted. A pause
invalidates automated performance acceptance.

## Recommended owner test without development tools

The branch-scoped [Windows workflow](../../.github/workflows/native-video-probe.yml)
builds Release x64 with the static MSVC runtime, runs CTest and exercises the
packaged software-decode path on a synthetic clip. Select a successful run for
this branch's exact head SHA in GitHub Actions and download
`pixelscope-video-probe-windows-x64-<full-sha>` from Artifacts (14-day retention).
Alternatively, public GitHub users without an Actions login can download
[the latest verified ZIP](https://github.com/delphykmc/pixelscope/blob/artifacts/native-video-probe/pixelscope-video-probe-latest.zip)
from the temporary CI-managed distribution branch. Use its Download raw file
button and check the ZIP SHA-256 in that branch's `build-info.json`.
Only successful Windows build/CTest/software smoke runs on this source branch
publish there. The distribution branch must never be merged into any source
branch; it contains the probe-only ZIP, provenance and a short README.
No FFmpeg binaries are rehosted. Check the source SHA before testing; failed
or superseded builds do not replace the latest successfully published ZIP.
Extract into a writable directory. No Visual Studio, CMake, Python or administrator
access is needed for the owner test. This is an unsigned experimental artifact,
not a PixelScope release; follow the local execution/security policy.

In PowerShell opened in the extracted directory:

```powershell
.\run-benchmark.ps1 -Video 'D:\Videos\4K30.mp4'
# Or quick play-only check:
.\run-benchmark.ps1 -Video 'D:\Videos\4K30.mp4' -Modes play
```

The helper verifies the EXE hash against build-info.json and, on first use,
downloads the exact FFmpeg LGPL shared SDK from its upstream distributor into
a local cache. This is not an installation or PATH change. The archive SHA-256
is pinned in ffmpeg-lock.json, and CI checks it against the publisher checksum.
Subsequent runs verify the cached archive and extract into a fresh temporary
directory. If the test PC cannot download from GitHub, download the exact
archive URL from ffmpeg-lock.json on an allowed PC and transfer the unmodified
ZIP, then pass `-FfmpegArchive 'D:\transfer\ffmpeg-....zip'`.
No automatic fallback to another version or mirror is allowed.

The artifact intentionally does **not** redistribute FFmpeg binaries; the
full original upstream SDK (including its notices) is used locally. This
keeps production redistribution, corresponding-source compliance and
integration out of the experiment. The upstream monthly build is pinned;
if it is removed or the checksum changes, fail closed and review a new lock.
Use Windows 10 22H2 or later x64 with a suitable GPU driver.

The script runs each mode independently, preserves the exit code and scalar
JSON (also on per-mode failure), reports GPU names/driver versions/refresh
rate from WMI if available, and writes a timestamped benchmark JSON alongside
the EXE. It does not include the video path, image data, machine name or
account. Share only that JSON; visually observe the play window and record
actual monitor cadence/GPU utilization separately. A zero script exit means
all requested modes completed, not that 4K playback passed the performance
gate. Software-only hosted smoke never establishes GPU acceptance.

## V02d-2 timing experiment and synthetic UHD input

Owner FHD baseline (head 3e383c608a9d, RTX 2060, 29.97 fps, WMI 59 Hz):
SW 106.03 fps, HW 670.34 fps, render 58.80 accepted presents/s,
play 1779 presents / 1799 decoded, 20 late drops (1.11%) in 60.05 s.
Owner observed normal smooth play and fast unpaced render. This is evidence
of FHD feasibility only; the render rate appears refresh/compositor limited.
No measured cause of drops or 4K performance approval yet.

The playback timer experiment defaults to a message-aware high-resolution
Win32 waitable timer. If unavailable, a standard waitable timer is used and
explicitly reported in `timer_kind`. A legacy Sleep comparison is retained.
The absolute PTS epoch, one-frame late-drop threshold, Present sync interval,
decoder ownership, swap chain and GPU surface pipeline remain unchanged.
The loop rechecks the steady-clock deadline after either a timer or message
wake; no active busy-spin or system-wide timer resolution change.

```powershell
.\run-benchmark.ps1 -Video 'D:\Videos\FHD.mp4' -Modes play -Timer legacy
.\run-benchmark.ps1 -Video 'D:\Videos\FHD.mp4' -Modes play -Timer highres
```

Compare `timer_kind`, `late_dropped`, `late_dropped_before_wait`,
`late_dropped_after_wait`, `decode_call_p95_ms`, `present_call_p95_ms`,
`pre_wait_lateness_p95_ms`, and `wait_return_lateness_p95_ms`. A before-wait
drop means already late before waiting (not necessarily decode-caused);
an after-wait drop means the threshold was crossed after that sample.
These are CPU observations, not display scanout times. On a completed play
run the two drop counts sum to total late_dropped, and decoded equals
presented plus dropped. Interrupted render/play reports unsubmitted_on_close.
Pause invalidates performance acceptance as before. DXGI frame-latency
waitable swap chain and multi-thread decode remain deferred until these
measurements justify a second experiment.

If no 4K file is available, generate a synthetic progressive CFR SDR video
with the same pinned FFmpeg SDK, no encoder installation (can take minutes):

```powershell
.\generate-test-video.ps1 -Output '.\probe-4k30.mp4'
# Optional NVIDIA GPU encode, if supported:
.\generate-test-video.ps1 -Output '.\probe-4k30-nvenc.mp4' -Encoder h264_nvenc
.\run-benchmark.ps1 -Video '.\probe-4k30.mp4'
```

Default is CPU libopenh264 (65 s, 3840×2160 at 30fps); CPU/encoder limits
are reported explicitly, no overwrite or silent codec fallback.
Use the same `-FfmpegArchive` argument for offline operation. The generator
validates decoded stream metadata via ffprobe, not visual equivalence or
real camera compression complexity. Hosted CI exercises a small FHD
software-encoded clip and the waitable timer API, not GPU pacing.

## V02d-3 — compatibility diagnostics and offline cache

Owner reported synthetic-video playback tests passed; performance numbers are
not yet available. A separate phone clip was reported as HEVC Main10 HLG,
BT.2020, rotated, short, with PTS gaps near 100 ms. This is not evidence of
engine lateness or HDR rendering support.

The optional explicit `-FfmpegArchive` takes priority over
`PIXELSCOPE_FFMPEG_ARCHIVE`, the verified persistent cache ZIP and automatic
download. The verified explicit archive is copied to the cache once; neither
the original nor the cached ZIP is deleted by normal cleanup. A cache lease
serializes packaged invocations; SDK folders older than one day are cleaned
on start and current SDK removal is best-effort in finally. Setup failures
produce a scalar report with a stable stage code even if no EXE ran.

```powershell
.\generate-test-video.ps1 -Output '.\probe-4k30.mp4' -FfmpegArchive 'D:\deps\ffmpeg.zip'
.\run-benchmark.ps1 -Video '.\probe-4k30.mp4'
.\run-benchmark.ps1 -Video '.\phone.mp4' -AllowShort -AllowVfr
```

Schema 2 includes input metadata and demux-only packet timing (sorted PTS,
bounded requested window plus one second, up to 100,000 retained samples).
Packet indices are zero-based sorted packet indices, **not decoded frame
indices**. The decoded timeline reports actual observed interval min/max and
zero-based violation indices up to 256 plus total count; strict decoding
still stops on the first invalid timestamp. Packet timing supplies independent
candidate evidence even when metadata rejects before benchmark decoder
initialization. Missing or unmeasured values are null or explicitly labeled.
All actionable metadata reasons are collected per mode; HDR/unsupported color
and display matrices block render/play, not decode-only. Neither rotation nor
HDR rendering is implemented. No raw FFmpeg logs or local paths in reports.
`-AllowShort` reduces requested window to whole seconds within known stream
duration (minimum one second); it is diagnostic, not a 60-second gate.
`-AllowVfr` permits strictly increasing irregular PTS in diagnostic playback,
with nominal rate 1–120 fps, no timestamp synthesis and no claim of CFR gate
success. Engine late drops remain separate from input PTS gaps. Invalid,
missing or nonmonotonic actual timestamps still reject. An input gap is not
proof that the camera dropped frames. Existing strict CFR acceptance unchanged.

## Build (Windows x64, optional)

Install Visual Studio 2022 with Desktop development with C++, Windows SDK,
CMake 3.21+, and an approved FFmpeg **7.x or 8.x shared x64 development**
distribution with matching MSVC import libraries (avcodec.lib, avformat.lib,
avutil.lib), headers, and DLLs. Do not download binaries from CMake or
copy DLLs into PixelScope. The isolated CI provisioning script checks a pinned
upstream archive before building. FFmpeg license/configuration and distribution
approval are separate gates; do not distribute the probe or dependencies
as a PixelScope release.

In a VS x64 Developer PowerShell, from repository root:

```powershell
git fetch origin
git switch --track origin/video/v02d-native-probe # first checkout only
# Subsequent checkouts: git switch video/v02d-native-probe; git pull --ff-only
$ff = 'C:\deps\ffmpeg-shared'
$env:PATH = "$ff\bin;$env:PATH"
cmake -S native/video_probe -B temp/video-probe-build -A x64 "-DFFMPEG_ROOT=$ff"
cmake --build temp/video-probe-build --config Release
ctest --test-dir temp/video-probe-build -C Release --output-on-failure
$probe = '.\temp\video-probe-build\Release\pixelscope_video_probe.exe'
```

The executable uses the DLLs on PATH; keep all versions from the same build.
On Linux only the portable timing test is supported:
`g++ -std=c++17 -Wall -Wextra -Werror native/video_probe/timing_test.cpp -o temp/v02d-timing-test`
then `temp/v02d-timing-test`. CMake on non-Windows also builds that test only.

## Four diagnostic modes

Use a local progressive CFR 4K 30/29.97 fps SDR MP4 **longer than 60 s**.
Test H.264 and HEVC separately. Synthetic test clip generation (optional;
FFmpeg CLI with libx264 enabled, outside runtime dependency):

```powershell
ffmpeg -hide_banner -f lavfi -i testsrc2=size=3840x2160:rate=30 -t 65 -c:v libx264 -preset ultrafast -crf 23 -pix_fmt yuv420p -colorspace bt709 -color_primaries bt709 -color_trc bt709 -color_range tv -an temp/probe-4k30.mp4
$clip = '.\temp\probe-4k30.mp4'
& $probe $clip sw 60
& $probe $clip hw 60
& $probe $clip render 60
& $probe $clip play 60
```

- **sw**: software decoder, no display.
- **hw**: D3D11VA decoder output surfaces, no display.
- **render**: hardware decode + D3D11 VP + Present(0), unpaced throughput.
- **play**: hardware decode + D3D11 VP + PTS clock + Present(1).
  Keep the window visible, do not pause, minimize or change display settings.
  The run exits automatically at the requested media duration.
  Use Space/Esc in separate short manual interaction tests.

Each mode prints scalar results only (no media paths/content); exit 0
means the requested media span was processed, 2 means incomplete/closed,
1 means error. Exit 0 is **not** the performance gate: read
`playback_submission_target_met` and inspect measured values.
The `decode_call_fps` excludes pacing, blit and Present; it is a CPU-call
throughput indicator for demux/decode, not independent GPU completion speed.
`end_to_end_decode_fps` includes all work in the mode;
`accepted_present_fps` counts successful Present calls, **not actual display
scanout**, and unpaced flip presents may be discarded by the compositor.
`present_gap_p95_ms` and `present_return_lateness_p95_ms` are CPU-observed
return-time metrics, not photon/display latency. The final GPU event query in all hardware modes
drains submitted GPU work; it cannot establish scanout. Memory is sampled
process working set, not total GPU memory or leak proof; CPU core-equivalents
is process CPU seconds / wall seconds (1.0 = one fully used logical core).
Report Task Manager Video Decode/3D utilization and GPU memory separately.

## Owner acceptance checklist (no performance claims before Windows)

- Build and CTest pass; all four modes complete for H.264 and HEVC where
  supported (explicit hardware failure is evidence of a capability limit).
- For the target clip: 60s uninterrupted play, 3840×2160, actual D3D11
  frames, zero readback, submission FPS within ±0.5% of nominal and late drop
  ≤ 0.1%. Render throughput should exceed 30 fps. Observe 30 fps actual
  displayed cadence with PresentMon (or equivalent), plus visual smoothness;
  accepted Present calls alone cannot pass this gate. Run on the same PC
  and clip in PotPlayer for comparison if available.
- Repeat play with 180–300s for memory plateau/stability; inspect GPU
  memory and process working set, not just sampled peak.
- Test short clip requested for 60s (incomplete, unless within the last
  frame of coverage), wrong codec, invalid input, non-CFR, and hardware
  unsupported profile (nonzero, no silent fallback). Verify Space pause/
  resume and Escape/Close, and repeat open/close as separate processes.
- Share only scalar diagnostics plus hardware/driver/FFmpeg version,
  codec/profile, clip duration, display refresh rate and observations.
- Keep PR #267 and V02d Draft. No merge, production packaging, V02e/V03 or
  integration decision until owner acceptance and review.

Reference API contracts: [FFmpeg D3D11 device context](https://ffmpeg.org/doxygen/7.1/structAVD3D11VADeviceContext.html),
[VideoProcessor input view](https://learn.microsoft.com/en-us/windows/win32/api/d3d11/nf-d3d11-id3d11videodevice-createvideoprocessorinputview),
[VideoProcessorBlt](https://learn.microsoft.com/en-us/windows/win32/api/d3d11/nf-d3d11-id3d11videocontext-videoprocessorblt),
[DXGI Present](https://learn.microsoft.com/en-us/windows/win32/api/dxgi/nf-dxgi-idxgiswapchain-present).
