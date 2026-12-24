# V02d-6: N-stream native probe (Issue #265)

Stacked on frozen dual PR #269, source SHA
`2780a4912da46c7a6d9dd1960c52d892941000eb`. Keep the single and dual
executables as regression references. Owner reported GTX 1650 dual native
render 113.2592 sets/s; paced 29.8096 accepted sets/s, 1789 accepted and 11
late dropped out of 1800. The strict target was not met. These are reported
submission figures, not observed scanout, and not an Intel iGPU baseline.

## Contract

- One to four independent local H.264/HEVC video decoders, one shared D3D11VA
  device, one owner thread, one GPU Video Processor and one Present per matched
  set. No CPU readback, no cross-device copies or silent SW/preview fallback.
- Equal source dimensions, 30/29.97 matched CFR; caller confirms corresponding
  content origins. First PTS normalized independently; no content alignment.
  All members advance together; a late set drops atomically. Reject an invalid
  input, discontinuity, excess skew or early EOF. Audio ignored.
- Native layouts: 1x1, 2x1, 2x2 (3 uses black fourth cell). For 4K sources
  these are 3840x2160, 7680x2160, 7680x4320 respectively. Explicit
  preview reduces the output to source width, retaining layout and aspect for
  normal even-sized inputs; source decode stays full resolution. Driver cap
  or surface allocation failures are diagnostics, not automatic fallback.
- Keep the strict native 60+ second 4K play gate: completed, no pause, shared
  device, expected set count, accounting, accepted fps within 0.5% of nominal,
  drop fraction <=0.001. A completed run may fail the gate. Preview, SW, HW
  and render are diagnostic-only. Present acceptance is not actual scanout.
- Report per-input decoded frame counts, PTS observations and rejected reasons,
  set decode / individual decode / Blit submission / Present / wait / gap /
  lateness p50/p95/p99/max. CPU time and sampled working set exclude GPU VRAM.
  Times are CPU-visible calls, not GPU execution timestamps. Startup is
  separately reported; paced active clock starts at first matched set.
- No new buffering or threads yet. Next stage is bounded scheduling/prefetch
  only after measuring the tail and distinguishing decoder/Present/timer stalls.
  Seek, exact extraction, broader formats, C ABI and UI integration are separate.

## Windows owner test (no compiler required)

One-time checkout of dedicated direct-file distribution branch (only after
successful CI publication):

```powershell
git clone -b artifacts/native-video-nstream-probe --single-branch https://github.com/delphykmc/pixelscope.git pixelscope-nstream-test
cd pixelscope-nstream-test
git pull --ff-only
$env:PIXELSCOPE_FFMPEG_ARCHIVE = 'C:\deps\ffmpeg-n8.1.3-9-g29e619e767-win64-lgpl-shared-8.1.zip'
$v = @('D:\video\a.mp4','D:\video\b.mp4','D:\video\c.mp4','D:\video\d.mp4')
.\run-nstream-benchmark.ps1 -Videos $v[0..1] -Modes hw,render,play
.\run-nstream-benchmark.ps1 -Videos $v[0..2] -Modes hw,render,play
.\run-nstream-benchmark.ps1 -Videos $v -Modes hw,render,play
.\run-nstream-benchmark.ps1 -Videos $v -Modes render,play -Preview
```

Start with `-Videos @($v[0])` for the same-GPU reference. Same clip repeated
is supported for initial stress testing but use distinct clips for final
qualification. Use >60 s SDR CFR H.264/HEVC 4K clips. Set the FFmpeg archive
only once per PowerShell session; successful hash-checked archive is cached.
Do not transfer source video or raw logs. Share the generated
`nstream-benchmark-*.json` or console summary. Run on GTX 1650 then on the
office-class iGPU; do not infer support from the discrete GPU result.

Source build: use the commands in README.md, then run
`ctest --test-dir temp/video-probe-build -C Release --output-on-failure`.
Windows CI compiles all three executables and runs only software/timing
smoke checks; native GPU rendering and owner performance remain mandatory.
The distribution branch contains generated EXEs/scripts only, no third-party
DLLs, no source clips, and must never be merged into product branches.
