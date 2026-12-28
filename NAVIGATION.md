# V02d-9: unified navigation and async playback probe

Standalone Win32/FFmpeg/D3D11 probe on top of the V02d asynchronous 1–4 stream benchmark. It does not integrate with Python or enable A/B, analysis, HDR or VFR support. The original independent N-stream benchmark remains unchanged as the performance control.

## Owner validation (Windows x64)

Pull the existing direct-file artifact branch after its build-info.json identifies the V02d-9 source commit (session_baseline_sha present). Use the existing hash-locked FFmpeg archive/cache; if not cached, pass `-FfmpegArchive <path>`.

```powershell
$v = 'E:\git\pixelscope_debug\probe-4k30.mp4'
.\run-navigation-probe.ps1 -Videos @($v,$v,$v,$v) -IndexSeconds 10 -Mode render
.\run-navigation-probe.ps1 -Videos @($v,$v,$v,$v) -IndexSeconds 10 -Mode render -Preview -Interactive
```

Use 1, 2, 3 or 4 identical or distinct supported CFR clips of equal dimensions. SW mode is an additional correctness diagnostic for 8-bit yuv420p; HW mode verifies exact timestamps without presenting. Native render uses the existing full-resolution tiled compositor; Preview reduces the output only. Use `-IndexSeconds 60` for a deeper prefix if clips are long enough. Indexing decodes the whole requested prefix on startup, so there is an intentionally visible startup cost. No full-length or unindexed seek is supported. The index cap is 600 seconds / 18,000 sets.

Auto mode starts, seeks forward/backward, steps, supersedes requests, cancels a request after its first decoded frame and resumes. It exits with a JSON report. Expected: completed=true, indexed_sets=300 for 10 s at exactly 30 fps, accepted=11, stale_results=0, inflight_cancel_verified=true; render present_accepted=11; SW sw_luma_checks=11 times the number of streams. Test distinct clips as well as duplicates. Interactive mode starts paused: Space toggles resume/pause, Left/Right select previous/next frame, PgUp/PgDn move 30 frames, Home/End select the prefix boundaries, Esc exits. Interactive play now uses the same generation-scoped FIFO and absolute-clock scheduler as the new Playback test. On pause/seek the queued generation is invalidated; resume starts from the last committed ordinal. The old independent N-stream executable remains the control.

## Contract

- The initial sequential decode records actual per-stream PTS in native time bases. CFR, dimensions and normalized inter-stream skew must meet the existing strict timeline contract.
- A random seek uses a backward keyframe seek, decoder flush and forward decode to the exact indexed PTS. Decode overshoot, missing/discontinuous PTS and incomplete sets fail closed; no nearest-frame substitution.
- One decoder-owner worker and a generation-scoped FIFO of at most 2 sets; cancellation is cooperative between decoder calls, and generation checks prevent stale publication. Only complete sets are accepted. The window/render thread remains separate.
- SW mode compares visible 8-bit Y-plane hashes against sequential decode. This is a luma identity diagnostic, not full color or GPU pixel identity. D3D11 mode checks timestamps and rendering submission only, not scanout.
- JSON reports prefix indexing latency, accepted ordinals (first 128), mixed successful request-to-accept latency sample quantiles (first 4096), accepted-request decode work, presentation submission count and explicit rejection reasons. The quantiles mix random seek, stepping and render submission; they are not a pure random-seek benchmark. Canceled work is not included in request_decode_work.

## Unified session verification

```powershell
.\run-navigation-probe.ps1 -Videos @($v,$v,$v,$v) -IndexSeconds 10 -Mode render -CacheMiB 0
.\run-navigation-probe.ps1 -Videos @($v,$v,$v,$v) -IndexSeconds 60 -Mode render -Playback
```

The first command is a cache-off correctness/latency control; compare it with the default cache-on automatic run. The second executes exact navigation, a short async resume from the committed ordinal, then a complete paced playback of the indexed prefix. Native 4K60-second target requires zero drops, near-nominal submission FPS and successful resume. Preview and SW/HW-only modes are diagnostic, not a native target. Check play_sets, play_accepted, play_presented, play_dropped, play_present_fps, resume_verified and playback_target_met; SW play_presented is zero by definition.

Cache policy: only immutable complete previously accepted sets enter a FIFO of at most 2 sets, with an estimated 128 MiB default surface-byte budget (configurable 0–128 MiB). A hit does not move the decoder cursor; a miss seeks exactly, or decodes forward at most 30 ordinals from a valid cursor. The estimate uses actual D3D11 texture dimensions and NV12/P010 logical bytes (SW uses plane strides); it measures cache ownership, not allocator residency or total GPU memory. Decoder pool reserves up to two extra surfaces per input for cache, in addition to the existing depth-2 playback reserve, and queued/in-flight/presenting sets have their own references. Cache off reserves no extra cache surfaces. A cache budget unable to hold two sets may provide little reverse benefit, by design. No GPU copies or readback are added.

JSON reports cache_hits, cache_peak_bytes, cache_evictions and separate forward_step, backward_step, jump, cache_hit_latency and cache_miss_latency distributions, using at most the first 4096 samples per category. Queue peak is bounded at 2. play_empty_waits counts empty-queue polls after a deadline, not distinct stall episodes. Continuous pacing uses the actual indexed PTS with absolute deadlines, dropping late render submissions rather than accumulating drift. Interactive play statistics are across segments, not a 60 s qualification; only Playback automatic mode evaluates the target. Indexing is still a startup cost.

The existing `run-nstream-benchmark.ps1` remains the 60-second throughput regression gate, including queue depth 2 and 1–4 native streams. Do not substitute interactive navigation for that benchmark.

## Source build

```powershell
$ff = 'C:\deps\ffmpeg-shared'
$env:PATH = "$ff\bin;$env:PATH"
cmake -S native/video_probe -B temp/video-probe-build -A x64 "-DFFMPEG_ROOT=$ff"
cmake --build temp/video-probe-build --config Release
ctest --test-dir temp/video-probe-build -C Release --output-on-failure
```

CI builds the binaries and validates automatic navigation on software-decoded synthetic fixtures (1–4 streams, long GOP and VFR rejection), cache hits with cache enabled, and continuous dual-stream resume/playback with cache disabled. Hardware navigation requires a physical Windows GPU owner test before merge.
