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

## V02d-7: bounded asynchronous scheduling

The previous section describes the V02d-6 sequential baseline; for V02d-7
the same executable additionally accepts `--queue=0..3` before input paths.
The PowerShell wrapper defaults to `-QueueDepth 2`; use `-QueueDepth 0` to
measure the sequential reference. Same input, source format, duration, timer,
output layout and drop gate must be used for paired comparisons.

One producer serially advances the independent decoders and checks the PTS
timeline; the UI/render thread owns the window, VP composition and Present.
The producer reserves one available FIFO slot before decoding. AVFrame clones
retain existing FFmpeg buffer references without CPU image copies. At most
three complete sets are queued, plus the consumer set and decoder-internal
references; FFmpeg receives queue depth + 2 extra hardware frames per decoder
for async mode. This bounds application queue storage but is not a VRAM
budget or measurement. The shared immediate context enables D3D11 multithread
protection; compound operations keep the FFmpeg context lock. GPU command
execution remains driver-controlled and is not proven concurrent.

Prefill the queue before anchoring the first playback deadline. Pausing
preserves the FIFO and shifts the clock; closing cancels the queue and joins
the producer before decoder/device teardown. Producer errors drain the
already-matched prefix then reach the main error/JSON path. Cancellation is
cooperative between decode calls, not an interrupt of a blocked I/O or driver
call. Queue depth, peak, produced/consumed counts, producer full waits,
consumer empty waits and prefill time are recorded. CPU timing is not actual
GPU execution or scanout. Native gate is unchanged.

Owner reported GTX 1650 V02d-6: 2-stream pass, 3-stream 29.8975 fps / 6 drops,
4-stream native 28.8808 fps / 67 drops, unpaced render 53.2894 fps,
4-stream preview 5 drops. The async target is no regression for 2-stream,
<=1 dropped set per 1800 for native 3/4-stream, and preview diagnostic
comparison, not a native pass. These were owner-reported results, not CI.

After `git pull --ff-only` from the existing owner distribution branch:

```powershell
$v = 'E:\git\pixelscope_debug\probe-4k30.mp4'
.\run-nstream-benchmark.ps1 -Videos @($v,$v,$v,$v) -Modes play -QueueDepth 0
.\run-nstream-benchmark.ps1 -Videos @($v,$v,$v,$v) -Modes play -QueueDepth 2
.\run-nstream-benchmark.ps1 -Videos @($v,$v,$v,$v) -Modes play -QueueDepth 3
.\run-nstream-benchmark.ps1 -Videos @($v,$v,$v,$v) -Modes play -QueueDepth 2 -Preview
```

Use comma-separated explicit arrays (no scalar multiplication).
Then check 1/2/3-stream at the best queue depth. Share console summaries or
JSON only. Actual screen-sized adaptive composition and GPU execution/VRAM
telemetry remain follow-up work, as do seek, DLL and UI integration.
