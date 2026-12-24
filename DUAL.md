# V02d-5 — dual native video probe (Issue #265)

ChatGPT-assisted. Source baseline PR #268 SHA
`4c4a7f4e0f112778b3c4a160efd99e1640e726f7`, owner Windows synthetic
4K30 play: decoded/present_accepted 1800/1800, wall 60.0592 s,
accepted_present_fps 29.9968, playback_submission_target_met=true.
Frozen distribution SHA `6cee10c087ad49a13087c312d79bfc477c1a68ee`.
Full raw JSON, actual scanout and memory plateau were not independently
verified. Do not move either baseline branch or merge the stack.

## Contract and implementation

Two distinct FFmpeg decoder contexts on one shared D3D11VA hardware-device
reference, one owner thread, independent demux and decoded surface pools,
one AVFrame held per input, no application frame queue. Decode A then B
for each pair. The first actual PTS of each source defines its relative
origin; the caller explicitly chooses corresponding clips. Equal stored
dimensions and equal nominal 30/29.97 rate are required; both decoded
timelines must satisfy the single strict CFR contract. Pair by ordinal,
normalized PTS skew <= 0.15 frame period, deadline = later relative PTS.
No content alignment, offsets, VFR, seek, HDR, rotation, audio, Python
integration or analysis. EOF or timestamp violation stops without stale
or one-sided Present. Late pairs drop together. Pause/close invalidates
the target; window is display-only.

One D3D11 Video Processor with two input streams, native side-by-side
BGRA canvas (2*source width by source height; UHD pair = 7680x2160),
one DXGI swap chain and one Present per accepted pair. Require device
MaxInputStreams/MaxStreamStates >= 2 and input/output format support.
No fallback, CPU readback, or inter-device transfer. Optional explicit
`-Preview` halves both output dimensions (3840x1080 for two UHD inputs)
to diagnose GPU output-size limits; never qualifies the native gate.
Actual monitor scanout is not measured by Present. Use local GPU
validation to establish performance; CI only exercises CPU decode.

## Owner test (Windows)

Separate temporary distribution:
[Dual ZIP](https://github.com/delphykmc/pixelscope/blob/artifacts/native-video-dual-probe/pixelscope-video-dual-probe-latest.zip).
Retains the single executable and same benchmark wrapper for regression;
single source branch and its original artifact remain unchanged. Use the
same pinned original FFmpeg ZIP through `-FfmpegArchive` or
`PIXELSCOPE_FFMPEG_ARCHIVE`; no third-party binaries rehosted.

```powershell
$env:PIXELSCOPE_FFMPEG_ARCHIVE = 'C:\deps\ffmpeg.zip'
.\run-benchmark.ps1 -Video '.\probe-4k30.mp4' -Modes play
# Start with same file twice to isolate throughput; each is opened independently.
.\run-dual-benchmark.ps1 -VideoA '.\probe-4k30.mp4' -VideoB '.\probe-4k30.mp4'
# Then independently generated or corresponding real clips of same format.
.\generate-test-video.ps1 -Output '.\probe-b-4k30.mp4'
.\run-dual-benchmark.ps1 -VideoA '.\probe-4k30.mp4' -VideoB '.\probe-b-4k30.mp4'
# Diagnostic only if native output setup fails:
.\run-dual-benchmark.ps1 -VideoA '.\probe-4k30.mp4' -VideoB '.\probe-b-4k30.mp4' -Modes play -Preview
```

Dual JSON includes per-source metadata, actual decoded counts and timing
diagnostics, pair counts, source frames/sec, pair Present cadence, paired
drops, normalized skew, stage failure, output size, GPU capabilities,
working set and CPU timing. All metrics exclude the wrapper preflight.
Share only scalar reports with approved policy. The native target requires
both UHD, 60+ media seconds, shared hardware device, complete pair
accounting, expected pair count, no pause, accepted pair cadence within
0.5% nominal and paired late-drop ratio <= 0.1%. Decode/render throughput
and real display cadence/memory stability are separately reviewed. Do not
claim GPU acceptance from SW CI. If performance is insufficient, inspect
decode call time, blit, Present and output capability before introducing
concurrent decode workers or changing surface/queue design.
