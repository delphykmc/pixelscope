# V02d-8: exact frame navigation probe

Standalone Win32/FFmpeg/D3D11 probe on top of the V02d asynchronous 1–4 stream benchmark. It does not integrate with Python, change the existing playback scheduler, or enable A/B, analysis, HDR or VFR support.

## Owner validation (Windows x64)

Pull the existing direct-file artifact branch after its build-info.json identifies the V02d-8 source commit. Use the existing hash-locked FFmpeg archive/cache; if not cached, pass `-FfmpegArchive <path>`.

```powershell
$v = 'E:\git\pixelscope_debug\probe-4k30.mp4'
.\run-navigation-probe.ps1 -Videos @($v,$v,$v,$v) -IndexSeconds 10 -Mode render
.\run-navigation-probe.ps1 -Videos @($v,$v,$v,$v) -IndexSeconds 10 -Mode render -Preview -Interactive
```

Use 1, 2, 3 or 4 identical or distinct supported CFR clips of equal dimensions. SW mode is an additional correctness diagnostic for 8-bit yuv420p; HW mode verifies exact timestamps without presenting. Native render uses the existing full-resolution tiled compositor; Preview reduces the output only. Use `-IndexSeconds 60` for a deeper prefix if clips are long enough. Indexing decodes the whole requested prefix on startup, so there is an intentionally visible startup cost. No full-length or unindexed seek is supported. The index cap is 600 seconds / 18,000 sets.

Auto mode starts, seeks forward/backward, steps, supersedes requests, cancels a request after its first decoded frame and resumes. It exits with a JSON report. Expected: completed=true, indexed_sets=300 for 10 s at exactly 30 fps, accepted=11, stale_results=0, inflight_cancel_verified=true; render present_accepted=11; SW sw_luma_checks=11 times the number of streams. Test distinct clips as well as duplicates. Interactive mode starts paused: Space toggles resume/pause, Left/Right select previous/next frame, PgUp/PgDn move 30 frames, Home/End select the prefix boundaries, Esc exits. Navigation is diagnostic, not the existing optimized asynchronous cadence path: interactive playback is not required to achieve real-time 30 fps.

## Contract

- The initial sequential decode records actual per-stream PTS in native time bases. CFR, dimensions and normalized inter-stream skew must meet the existing strict timeline contract.
- A random seek uses a backward keyframe seek, decoder flush and forward decode to the exact indexed PTS. Decode overshoot, missing/discontinuous PTS and incomplete sets fail closed; no nearest-frame substitution.
- One decoder-owner worker and a bounded latest-request mailbox; cancellation is cooperative between decoder calls, and generation checks prevent stale publication. Only complete sets are accepted. The window/render thread remains separate.
- SW mode compares visible 8-bit Y-plane hashes against sequential decode. This is a luma identity diagnostic, not full color or GPU pixel identity. D3D11 mode checks timestamps and rendering submission only, not scanout.
- JSON reports prefix indexing latency, accepted ordinals (first 128), mixed successful request-to-accept latency sample quantiles (first 4096), accepted-request decode work, presentation submission count and explicit rejection reasons. The quantiles mix random seek, stepping and render submission; they are not a pure random-seek benchmark. Canceled work is not included in request_decode_work.

The existing `run-nstream-benchmark.ps1` remains the 60-second throughput regression gate, including queue depth 2 and 1–4 native streams. Do not substitute interactive navigation for that benchmark.

## Source build

```powershell
$ff = 'C:\deps\ffmpeg-shared'
$env:PATH = "$ff\bin;$env:PATH"
cmake -S native/video_probe -B temp/video-probe-build -A x64 "-DFFMPEG_ROOT=$ff"
cmake --build temp/video-probe-build --config Release
ctest --test-dir temp/video-probe-build -C Release --output-on-failure
```

CI builds the binaries and validates automatic navigation on software-decoded synthetic fixtures (1–4 streams, long GOP and VFR rejection). Hardware navigation requires a physical Windows GPU owner test before merge.
