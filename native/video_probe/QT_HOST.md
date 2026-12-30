# V02d-13 — progressive startup / independent Qt host

No production Pixelscope UI is changed. The standalone CPython 3.10 x64 /
PySide6 6.4.2 host loads the same native C ABI DLL with ctypes. Existing
Pixelscope Python environments can be reused; the artifact does not contain
Python or Qt binaries. FFmpeg remains the locked external SDK.

## Active application runtime — read before staging

The production Viewer accepts **only** the exact candidate pinned by its checked-out
application source (`src/pixelscope/video/runtime.py`). The artifact branch tip
is a build-publication channel, not an application release channel. Do not use
its latest DLL or mix an SDK/runtime staged for another application revision.
Native-only probe instructions below may refer to historical moving artifacts.

Active **V02g12 / V02g11 native** candidate (Windows CI SW passed; physical
GPU and owner Windows pending):
source `5efaa066ffeb0ed9dcc438a021857c368e8c6b28`, artifact
`91136cb5e8a8728c7e61c3120f720d8c76a3d4bb`, bridge SHA256
`37cfefb32ae9926f51ff7a67922d45b063d868451e1eccbb26bae5bbf4f24908`.
The binary is independently hashed from the exact Git artifact and matches its
manifest. The prior V02g9 pin d85eb16c is owner-confirmed for /MT and M2(1)
full-clip EOF only; neither it nor branch-tip 7e42f32e is accepted by this new
application pin. Do not relax verification.

From the application checkout, derive the exact artifact coordinates from its
runtime module (requires only the existing Python environment):

```powershell
$py = '.\.venv\Scripts\python.exe'
$env:PYTHONPATH = "$PWD/src"
$pin = (& $py -c 'import json; from pixelscope.video import runtime as r; print(json.dumps(dict(commit=r.BRIDGE_ARTIFACT_COMMIT,path=r.BRIDGE_ARTIFACT_PATH,sha=r.BRIDGE_SHA256)))') | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or -not $pin.commit) { throw 'Cannot read app runtime pin' }
git fetch origin artifacts/native-video-phone-candidate
if ($LASTEXITCODE -ne 0) { throw 'Artifact fetch failed' }
$artifact = "$PWD/temp/phone-artifact-$($pin.commit.Substring(0,12))"
if (-not (Test-Path $artifact)) { git worktree add --detach $artifact $pin.commit; if ($LASTEXITCODE -ne 0) { throw 'Artifact checkout failed' } }
if ((git -C $artifact rev-parse HEAD).Trim() -ne $pin.commit) { throw 'Wrong artifact commit' }
$bridge = Join-Path $artifact $pin.path
if ((Get-FileHash $bridge -Algorithm SHA256).Hash.ToLowerInvariant() -ne $pin.sha) { throw 'Wrong bridge hash' }
```

Use `$bridge` in the existing `video_native_runtime_smoke.py --bridge` staging
command. Use a fresh runtime directory for a changed pin. The locked FFmpeg
archive may be reused. These coordinates, not the newest artifact branch tip,
are authoritative for the tested application branch.

## Normal playback versus cancellation

The Qt probe performs **one** open/index, one timed playback, one close and one
cooperative shutdown. Unlike the V02d-11 stress test it does not run a failed
open, seek burst or reopen/index before exit. The existing stress script remains
available and CI still exercises it.

The Qt event loop polls snapshots and completions with a 15 ms precise timer.
The host keeps a single native child HWND alive until STOPPED and destruction,
including when the user closes the host during work. No UI-thread decoder,
blocking command wait or Python frame copy. The host displays opening/indexing,
first-frame wait, playback and closing states. The renderer's native composition
resolution stays fixed; DXGI scales into an aspect-fit child surface on resize.
No ResizeBuffers or change to the GPU playback path. Paused repaint, minimized
or occluded rendering, device-loss recovery and production viewer integration
are not qualified by this probe.

Shutdown requests cooperative OPEN cancellation between decoder/index
checkpoints. A blocking FFmpeg/driver operation or GPU drain is not forcibly
interrupted; the UI remains responsible for processing events until STOPPED.
Only the diagnostic runner has an external watchdog. OPEN may win the race;
cancel_verified=false with open_outcome=0 means completed-before-cancel,
not a cancellation proof.

## Progressive startup (default)

OPEN performs metadata checks and verifies one complete synchronized decoded
set, rather than decoding the entire requested interval. The existing bounded
worker extends the contiguous PTS index during playback and on demand during
seek. No second decoder, speculative frame mapping, persistent index or GPU
readback is introduced. The native queue and accepted-frame cache are unchanged.
The Qt host displays an indeterminate progress bar until the first accepted set.

Known ordinals retain exact decoded PTS identity (plus SW luma verification).
An unseen distant ordinal must extend the verified prefix sequentially; this
can take longer than a known seek. The engine uses a 30-second *no-progress*
timeout for progressive seek/prefill; the diagnostic host has an independent
wall-clock watchdog. Late CFR/skew or format failures fault before accepting
the invalid set; earlier verified sets may already have been displayed.
Metadata rejection still occurs during OPEN. This is not whole-clip validation
before playback. Explicit `-Eager` restores the previous full decoded index and
packet preflight. The original C ABI open function remains eager.

## Owner commands

On artifacts/native-video-nstream-probe (no VS needed):

```powershell
git pull --ff-only
$v = 'E:\git\pixelscope_debug\probe-4k30.mp4'
# Use the existing Pixelscope environment, if python.exe is not already active.
$py = 'C:\path\to\pixelscope\.venv\Scripts\python.exe'
.\run-qt-host-probe.ps1 -Videos @($v,$v,$v,$v) -Seconds 60 -Mode render -Python $py
.\run-qt-host-probe.ps1 -Videos @($v,$v,$v,$v) -Seconds 60 -Mode render -Preview -Python $py
.\run-qt-host-probe.ps1 -Videos @($v,$v,$v,$v) -Seconds 60 -Mode render -CancelOpen -Python $py
# Optional same-machine baseline
.\run-qt-host-probe.ps1 -Videos @($v,$v,$v,$v) -Seconds 60 -Mode render -Eager -Python $py
```

If the pinned PySide6 environment is active, omit -Python. The usual
-FfmpegArchive override/cache works as before. During playback, manually move and
resize the window and observe that all videos remain visible and undistorted.
An automatic resize checks that the child HWND is unchanged and geometry changes.
Render playback requires resize_verified=true; SW diagnostic does not gate Qt geometry.
The automatic exit follows normal CLOSE/STOPPED. Manual close before normal
playback completes is a user-aborted diagnostic, not a passing playback sample.

## Metrics and interpretation

- provision_ms and preflight_ms: wrapper overhead before Qt launch.
- open_ms: open submission to observed completion (includes full verified index
  and renderer attach in eager mode; one verified set and renderer attach in progressive mode). first_frame_ms: open submission to first accepted set;
  play_to_first_frame_ms: PLAY submission to first accepted set. These have
  host polling granularity and are not optical display latency.
- progressive, verified_at_open (must be 1 in progressive mode),
  verified_at_first_frame, expected_sets: actual verified prefix vs requested
  final set count. At normal playback completion the prefix must reach expected_sets.
  startup_target_met: host first_frame_ms <= 3000; not a hosted CI timing gate.
  Initial wrapper preflight/provisioning and Python launch are separate overheads;
  compare preflight_ms too. Native progressive index_ms measures initial seed only;
  native PTS statistics cover the committed prefix, not rejected/unverified rows.
- close_ms: CLOSE submission to observed completion; shutdown_ms: shutdown
  request to STOPPED; cancel_ms: cancellation request to STOPPED.
- heartbeat: per-phase timer callback interval distribution (p95/max/count);
  heartbeat_max_ms: maximum observed interval, not GPU frame duration.
  No guaranteed real-time threshold on hosted CI. For owner runs, investigate
  gaps above 100 ms, especially opening and closing; compare repeated runs.
- resize_verified: same native handle and changed child geometry on automatic
  resize; visual correctness is a separate owner check.
- Native at exactly 30 fps, 60 seconds: 1800 sets, zero drops, approximately
  30 present FPS, queue peak <=2 and playback_target_met=true. Preview has no
  native target (false by design). SW has no actual presentation.
- Cancellation: completed=true, cancel_verified=true, open_outcome=4 and all
  admitted request completions drained. If active-open race is missed, repeat
  with a longer clip. A completed-before-cancel race is explicitly reported.

Share the five console summary lines or qt-host-benchmark-*.json. The owner
Windows GPU check is required before integration. Hosted CI uses a small SW
diagnostic (no real-time or widget-geometry gate); no production pytest/UI
suite is added to CI.


### V02g11/V02g12 — owner seek recovery and fast Full clip

Native Windows CI (source 5efaa066) passed static CRT PE inspection, Qt-first
real DLL lifecycle, WARP and six contracts, SW VFR/single/edited 12→11 and
12→10, 12→9 rejection, and 300 actual DLL random seek/play/pause operations
on HEVC B-frame edited 96→95 (three seeds 17/41/83, open 16.0 ms on the tiny
hosted SW fixture, ready_indexed=1 and final position=94). Not a 4K/HW latency
or performance claim.

When the complete MOV/MP4 index predicts a valid playable count, full-clip
OPEN verifies one actual decoded seed. The Viewer shows estimated playable
count and EOF pending until the final indexed row is verified atomically with
actual decoder EOF; then the excluded sample count is confirmed. Ambiguous
index remains on the slower eager EOF path. See BRIDGE.md. No change to
multi-stream positive-prefix SDR or single HDR restriction.

Owner test from the new stacked application branch:

```powershell
git fetch origin
git switch video/v02g12-fast-open-viewer
git pull --ff-only
# Run the pin-derived artifact checkout commands in the first section.
$archive = 'C:\deps\ffmpeg-n8.1.3-9-g29e619e767-win64-lgpl-shared-8.1.zip'
$v = 'E:\git\pixelscope_debug\probe-4k30.mp4'
$rt = "$PWD\temp\v02g12-runtime"
& $py scripts/video_native_runtime_smoke.py --archive $archive --runtime-dir $rt --bridge $bridge --video $v --qt-first
if ($LASTEXITCODE -ne 0) { throw 'Runtime smoke failed' }
$env:PIXELSCOPE_VIDEO_RUNTIME_DIR = $rt
$env:PIXELSCOPE_FFMPEG_ARCHIVE = $archive
# Change to the actual M2(1) clip, not the SDR staging fixture.
$phone = 'E:\git\pixelscope_debug\M2(1).mp4'
& $py native/video_probe/seek_stress_smoke.py --dll "$rt\pixelscope_video_bridge.dll" --sdk-bin $rt --video $phone --mode hw --play-max-seconds 1.2
& $py -m pytest -q tests/ui/test_video_viewer.py tests/unit/test_video_playback.py tests/unit/test_video_native_session.py
& $py -c "from pixelscope.app.application import main; raise SystemExit(main())"
```

On repeated runs with the same verified runtime directory omit the smoke
`--bridge` argument (runtime staging refuses to overwrite any directory).
Measure GUI Full clip OPEN on SDR 65 s and M2(1), verify estimated/confirmed
count, random seek / play / pause including the last actual frame, HDR visual
output, and 1–4 stream positive-prefix SDR performance. If ready_indexed is
greater than one in full clip, report it with open_ms; eager fallback is
intentional for an ambiguous index. No merge before physical GPU owner
verification and full pytest.
