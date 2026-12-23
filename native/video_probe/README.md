# V02d — isolated native video performance probe (Issue #265)

ChatGPT-assisted implementation. Stacked on PR #267 at
`f00b79fa8fe5409c28d322b9a9d638fc58c3db91`. No changes to the existing
Python playback path, UI, analysis, public interfaces, packaging or Handoff.
This is an experiment, not a supported PixelScope video engine. No stage
merge until owner Windows validation and a subsequent integration decision.

## Narrow scope

Prove **one local 3840×2160 progressive SDR H.264 or HEVC video at 30 or
29.97 fps for at least 60 seconds**. MP4 is the owner test container.
The decoder accepts other FFmpeg-readable local containers for the same
codec/timing contract, but no other container is qualified. No network I/O
or URLs are supported acceptance inputs. No audio, seek, A/B, Python DLL,
analysis, or packaging. No software fallback in hardware modes: fail visibly.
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

## Build (Windows x64)

Install Visual Studio 2022 with Desktop development with C++, Windows SDK,
CMake 3.21+, and an approved FFmpeg **7.x or 8.x shared x64 development**
distribution with matching MSVC import libraries (avcodec.lib, avformat.lib,
avutil.lib), headers, and DLLs. Do not download binaries at build time or
copy DLLs into PixelScope. FFmpeg license/configuration and distribution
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
- Keep PR #267 and V02d Draft. No merge, packaging, V02e/V03 or
  integration decision until owner acceptance and review.

Reference API contracts: [FFmpeg D3D11 device context](https://ffmpeg.org/doxygen/7.1/structAVD3D11VADeviceContext.html),
[VideoProcessor input view](https://learn.microsoft.com/en-us/windows/win32/api/d3d11/nf-d3d11-id3d11videodevice-createvideoprocessorinputview),
[VideoProcessorBlt](https://learn.microsoft.com/en-us/windows/win32/api/d3d11/nf-d3d11-id3d11videocontext-videoprocessorblt),
[DXGI Present](https://learn.microsoft.com/en-us/windows/win32/api/dxgi/nf-dxgi-idxgiswapchain-present).
