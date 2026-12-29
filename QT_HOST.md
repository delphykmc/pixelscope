# V02d-13 — progressive startup / independent Qt host

No production Pixelscope UI is changed. The standalone CPython 3.10 x64 /
PySide6 6.4.2 host loads the same native C ABI DLL with ctypes. Existing
Pixelscope Python environments can be reused; the artifact does not contain
Python or Qt binaries. FFmpeg remains the locked external SDK.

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
