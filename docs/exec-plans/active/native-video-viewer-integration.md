# Execution plan: Native Video Viewer integration (V02e–V04)

Status: V02e merged; V02f independent Viewer candidate — owner validation pending
Owner: Core / public upstream
Branch: `video/v02f-native-viewer`, refs #265; V02e PR #280 merged
Last updated: 2026-12-29

## Goal

Use the already-qualified native video engine from the existing Pixelscope
application, first as an opt-in independent video window. Establish a safe,
testable runtime bridge before expanding the Viewer or integrating analysis.
The standalone engine remains the performance reference, not a replacement
for the still-image app.

## Current baseline and ownership

- MAIN `c383138d1125d5ba65c6194be1df94811161440f` (#278); post-merge Windows native,
  change-scope and User Guide CI passed. Qualified native source
  `aca5e5a8ae947f9b371175759228abdb5af884ed`.
  See [engine freeze record](native-video-engine-freeze.md).
- C ABI v1 in [video_bridge.h](../../../native/video_probe/video_bridge.h),
  [bridge contract](../../../native/video_probe/BRIDGE.md) and
  [Qt host qualification](../../../native/video_probe/QT_HOST.md).
  Do not import the standalone smoke-script implementation as a production API.
  Preserve historical #266/#267; do not merge their old Python player.
- Core, generic viewer/video, analysis and releases are public/upstream-owned.
  Enterprise IQA is exclusively downstream-owned. The old temporary handoff
  has no active development or delivery role; neither sync nor cleanup is part
  of this plan. Existing generic host/API and public contract compatibility
  policy stays intact (see [ownership contract](../../iqa/IQA_OWNERSHIP.md)).
  No private integration dependency. Existing #279 tracks intermittent UI test
  settlement independently.

## Scope and design

### V02e — runtime adapter only

Add a narrow Qt-free Python runtime/session module under the existing Core
package (for example `pixelscope.video`, subject to architecture review).
The only runtime interface is the pinned Windows x64 C ABI DLL; do not use
OpenCV as a hidden fallback or create a second playback clock.

- Explicit, local, absolute trusted runtime directory; verify bridge and
  dependency identity against a trusted manifest digest or reviewed allowlist
  pinned independently of the runtime directory (a co-located replaceable
  manifest is not authentication). Verify extracted DLL byte hashes including
  transitive FFmpeg DLLs against the approved inventory and hash-locked SDK.
  Canonicalize paths and reject reparse/symlink escape. Perform expensive
  integrity verification and loader initialization off the future GUI thread.
  Use explicit Windows loader flags
  restricted to the approved co-located runtime and System32, no implicit
  current-directory/PATH/working-folder search or video-adjacent loading.
  Check already-loaded conflicting bridge/FFmpeg modules by actual identity
  and path; fail closed instead of relying on loader search order. Serialize
  process-wide runtime identity/load/lifetime; retain any approved search
  directory handle and library until all sessions have been destroyed. Do not ship unsigned
  or unreviewed third-party binaries through the main source tree. Test owner
  can stage the already-qualified artifact and exact hash-locked SDK manually.
  Dependency provenance, license/notices and production packaging are a later
  dedicated gate. Preserve CPython 3.10 x64 and PyInstaller 5.7 onedir.
- Lazy import/load/availability query: unsupported platform/architecture,
  missing/corrupt library, incompatible ABI/exports, SDK missing, and native
  open failure are explicit and actionable. No dependency on the DLL for
  startup or still-image features. Runtime availability is not a guarantee of
  hardware codec support. A real render OPEN establishes actual support;
  current ABI has no general adapter capability-query export.
- Exact ctypes struct size/alignment (72/288/152 bytes) and ABI v1,
  explicit typed command/result enums. Use progressive OPEN; validate path
  count/arguments without synchronous per-frame or network file I/O on GUI.
  Every accepted request receives exactly one completion; dispatch
  acknowledgment is NOT presented-frame success. Poll bounded completions
  and snapshot; account PV_BUSY, superseded requests, faulted state,
  generation and expected vs verified prefix, without unbounded retries.
  Own a host epoch per handle/open because request IDs can reset on new handle,
  native generation resets on OPEN, and last_completed_id is not monotonic.
  Query expected sets after stable successful OPEN (separate API/lock); do
  not treat two asynchronous getter calls as an atomic snapshot.
- Single owner for host-side handle, no calls after destroy, no finalizer
  reliance, no blocking waits in GUI. Preserve borrowed HWND through close
  completion or STOPPED and final destroy. CLOSE is a reusable queued engine
  transition, not an interruption of executing OPEN. To cancel active OPEN,
  request terminal shutdown, drain all admitted completions, await STOPPED,
  destroy once, then create a new session for reopen. Recover FAULTED through
  CLOSE or terminal shutdown; do not PLAY after SEEK until the requested
  accepted paused position is observed. Blocking native I/O remains
  cooperative; no forced in-process thread termination. On app shutdown,
  initiate asynchronous stop and defer actual widget/parent destruction
  until engine STOPPED. No blocking GUI teardown or global worker drain
  introduced by video. Build fake-library/session tests for every transition.
- Keep render engine source and ABI frozen unless a repeatable blocker requires
  a separately reviewed engine correction and regression gate.
- No production menu, visual widget or packaging modification in V02e.
  An optional independent diagnostic may use real DLL SW mode for ABI smoke
  (no claim of SW presentation). V02e is mergeable separately once its
  actual DLL and deterministic contract checks pass.

### V02f — application-connected independent Video Viewer

One opt-in nonmodal video window, reachable via a minimal File > Open Videos
action (provisional UX; owner review before implementing). Explicitly select
1–4 local files; reuse the qualified Qt child HWND rendering pattern. Do not
replace existing main-window image viewer, Files registry, Memo, session or
analysis pipelines. Native GPU presentation, no normal-play frame readback.
One window/session initially; explicit open/cancel/close/reopen, play/pause,
stop, timeline, step, seek and atomic accepted-set position. Indeterminate
loading/progress and clear error for unsupported hardware/source. The host
adapts state, not frame pixels; use request IDs and generations to fence stale
responses. A seek-0 initial paused preview, if implemented, is distinct from
a ready-to-end playback benchmark (do not double count accepted frame 0).

The current probe accepts only an explicit integer 1–600 second prefix from
first decoded frame (not arbitrary in/out), up to 18,000 verified sets, CFR
30/29.97, same dimensions/rate and supported H.264/HEVC SDR. Every selected
source must cover the prefix; do not silently trim to the shortest. Unknown
duration or late fault is surfaced; use the ABI expected-set count, not a
hardcoded 1,800 except for exactly 30 fps × 60 s. Show the requested prefix
and available verified prefix; no silent full-clip/truncated-duration claim. Defer long-clip/full duration policy,
mixed dimensions/rates and VFR/HDR support to separately designed contracts.
The current SW mode does not render. If no D3D11VA render support, fail
gracefully and leave still-image work unaffected; explicitly defer true SW
render fallback rather than mislabeling CPU decode-only as playback.

Verify paused repaint, minimized/occluded recovery, child size/DPI, close
while opening/seeking/playing, main-window exit while video window alive,
and application re-open with same/new source. Before implementing V02f,
review MainWindow's existing folder-registration close filter and
`_confirm_close_request()`. A user's rejected close prompt must leave video
alive; after confirmed close, defer actual main/window destruction until the
video session drains and request one final ordinary close. Coordinate with
existing two-phase close rather than block in contribution.shutdown() or
re-enter prompts. Test prompt rejection and repeated close. The independent probe did not
qualify all these. If paused repaint requires changes, isolate native
correction rather than draw via Python. Keep actual Windows GPU qualification
before claiming performance.

### V02g — spatial presentation / synchronization

After V02f acceptance, design GPU-native per-stream view transforms,
synchronized pan/zoom and physical 100%, layout/primary source and explicit
time/ordinal alignment/offset. The current engine's grid composition is not
an implementation of those features. No readback on play. Different source
content must not be claimed aligned merely by matching PTS relative to each
source start. Distinct-source GPU performance and representative Intel/AMD
integrated GPU qualification are needed. SW fallback is a separate design,
not a mandatory native performance claim. Decide whether to evolve the
standalone window or use another explicitly owner-approved workspace only
after real usability evidence.

### V03/V04 — analysis boundary (later)

Stop at paused exact accepted frame set; define canonical original decoded
domain, explicit color/range/geometry semantics, bounded on-demand frame
transfer and immutable generation identity. Reuse existing Core numerics
only through those contracts, never feed rendered preview into numeric
analysis. Introduce paused ROI/Statistics/Histogram/Difference only after
exactness and device transfer are validated. Quick Scan/time trend/hotspots
is an independent cancellable workload after V03, not a step of playback.
No Enterprise IQA work in any slice.

## Validation and gate

- V02e: deterministic unit tests fake ABI, return codes, malformed
  manifest/ABI, missing DLL and unsupported OS, command capacity, completion
  correlation/supersession, shutdown/drain/destroy and exactly-once lifetime.
  Real Windows x64 C ABI SW fixture tests and qualified artifact hash/provenance.
  Import/start application without DLL, existing Core image workflow unaffected.
- V02f: real local Windows owner test on existing qualified hardware, same
  4×4K30 60 seconds (1,800 timed sets, 0 drops, approximately 30 accepted
  presents/sec, queue peak <=2, first-frame <=3 s) with 1/2/3/4 streams,
  four distinct sources when available, FHD, repeated open/close, seek/play,
  resizing/occlusion and missing/unsupported runtime. Report actual test
  scopes, no universal 4K/GPU/optical fidelity claim. Real-engine benchmark
  uses equivalent OPEN→PLAY path; paused-first path is measured separately.
- Regression: existing image tests and applicable public generic contract
  guards unchanged; owner pinned normal-GC full pytest before merge, hosted
  CI focused deterministic coverage only, no Qt timing/geometry gate.
  Run docs checker for plan changes. No PyInstaller execution without separate
  owner authorization. No actual engine source or existing UI change in this
  preparation commit.
- Small reviewable stage PRs from accepted main, independent review,
  Windows owner gates before merge. No unvalidated integration branch linked
  to app release. Main is source baseline; release packaging is separately
  reviewed.

## Progress log

- 2026-12-29: V02d completed, #278 merged and main post-merge CI passed.
  Owner confirmed Core and Enterprise IQA development ownership split is
  already settled; do not reopen old handoff work. V02e–V04 proposed.
  Plan preparation only; no new runtime or feature implemented yet.
- 2026-12-29: Independent plan review found no P1 blockers. Clarified three
  P2 items before coding: independently pinned runtime manifest + DLL module
  collision detection, queued CLOSE vs terminal OPEN cancellation, and
  explicit prefix/duration semantics. Follow-up review added per-handle/open
  host epoch and MainWindow confirmed-close coordination gate. No engine or
  app source changed.

## Completion summary

V02e adapter candidate: `pixelscope.video` is lazy and Qt-free. It binds the
frozen ABI, verifies the qualified bridge digest and locked SDK archive,
rejects unexpected DLLs / module collisions, uses restricted Windows loader
flags, and pins the DLL for process lifetime. It owns request IDs per
handle/open epoch, handles backpressure, gates PLAY on accepted SEEK
position, and supports cooperative shutdown/drain/destroy. The runtime
directory must be a trusted local directory with no concurrent writes or
third-party module loading; this is not a sandbox for malicious in-process
code. No production UI, readback, native engine or distribution changes.

Independent implementation review found two P2 issues (preloaded identical
path DLL and PLAY before observed SEEK acceptance); both were addressed with
focused fake regressions. Local stdlib fake ABI tests passed (13 tests,
CPython 3.12 Linux); actual Windows DLL, CPython 3.10 focused CI, repository
Ruff/mypy/docs gates and owner-local full pytest remain required. The focused
Windows workflow includes a real SW-only test of the exact artifact revision
`5afe53f962a74612bd268eb5793b864371849902`, using the locked SDK and public synthetic
fixture; the owner-local gate remains authoritative. No claim
of GPU presentation in the SW diagnostic.

### V02e Windows owner test

From the PR branch, use the existing qualified artifact branch and the
same manually downloaded locked FFmpeg ZIP (no installer or download is
required). If the artifact is already in a separate checkout, use that
directory instead of creating a worktree. The runtime directory must not
already exist for the first staging command.

```powershell
git fetch origin
git switch video/v02e-native-runtime
git pull --ff-only
git fetch origin artifacts/native-video-nstream-probe
git worktree add --detach temp/native-video-artifacts 5afe53f962a74612bd268eb5793b864371849902
$env:PYTHONPATH = "$PWD/src"
$py = '.\.venv\Scripts\python.exe'
$archive = 'C:\deps\ffmpeg-n8.1.3-9-g29e619e767-win64-lgpl-shared-8.1.zip'
$v = 'E:\git\pixelscope_debug\probe-4k30.mp4'
$rt = "$PWD\temp\v02e-runtime"
& $py -m unittest discover -s tests/unit -p 'test_video_native_*.py' -v
& $py scripts/video_native_runtime_smoke.py --archive $archive --runtime-dir $rt --bridge "$PWD\temp\native-video-artifacts\pixelscope_video_bridge.dll" --video $v
& $py scripts/video_native_runtime_smoke.py --archive $archive --runtime-dir $rt --video $v
& $py scripts/check_docs.py
& $py -m pytest -q
```

The first smoke invocation stages the DLLs; the second reuses them and still
verifies the original archive and every DLL. Change archive and video paths
to the actual local paths. No SDK download/Visual Studio required. Expected
JSON: `pass=true`, 30 expected sets for a one-second exact 30fps clip,
`sw_end_position=29`, `sw_presented=0`, failed/rejected invalid OPEN,
successful or cancelled shutdown OPEN, and `destroyed=true`. Repeat with
a valid different FHD/4K source if convenient. An incompatible clip is not
a pass; report the JSON error code rather than a private file path.

### V02e closeout (2026-12-29)

PR #280 merged as `c8e8e3252957da6ef08ed9b95c22e7b493e045d7`
after owner Windows DLL and full pytest PASS, four CI workflow successes
and independent re-review. The frozen engine/ABI/qualified artifact remain
unchanged.

### V02f candidate implementation

The Core File > Open Videos action raises one independent top-level Viewer
(parent-owned by MainWindow). Its own Open videos action selects 1–4 sources;
explicit prefix (1–600 s, default 60) requests the same length for all.
The runtime is opt-in through two explicit absolute trusted path variables;
no runtime verification or DLL load occurs on application startup. Verification
runs on a plain single-worker executor; the GUI polls its result and creates
the Session on the GUI thread. No auto-play or implicit seek-0: click Play
from READY for the comparable 60 s benchmark. Only metadata is polled;
the native fixed-grid renderer owns the child HWND. No source registration,
analysis, IQA, packaging or native engine changes.

A bounded Playback policy permits one accepted GUI command at a time.
Enable play/seek only after successful OPEN; following SEEK, wait for
completion plus matching accepted PAUSED position/new generation. Slider
submits on release or discrete keyboard change. Initial READY has no
accepted frame. Close videos requests terminal cooperative shutdown and
drains all admitted completions before destroy; reopening creates a new
handle. Failed native OPEN, late fault and missing/incompatible runtime
are errors rather than automatic software fallback. Progress and actual
position/verified-prefix/timed-play counts, queue peak, observed OPEN dispatch
latency and first PLAY-present polling latency are shown. These host timings
exclude the separate runtime integrity check and include GUI polling delay; they
are observational only and never pace playback. Main close checks
the existing confirmation before deferral; registration/path prep filters
remain authoritative. A cancelled Review prompt leaves the video alive.
Main close continues after the child completes close. No global worker
join was added by video.

#### Windows owner verification

Use the V02e staged runtime and the same locked archive, with the new
branch checked out. If using a new checkout, point both environment
variables at the existing absolute local paths. This opt-in integration
is not yet bundled into the release.

```powershell
git fetch origin
git switch video/v02f-native-viewer
git pull --ff-only
$env:PYTHONPATH = "$PWD/src"
$env:PIXELSCOPE_VIDEO_RUNTIME_DIR = "$PWD\temp\v02e-runtime"
$env:PIXELSCOPE_FFMPEG_ARCHIVE = 'C:\deps\ffmpeg-n8.1.3-9-g29e619e767-win64-lgpl-shared-8.1.zip'
$py = '.\.venv\Scripts\python.exe'
& $py -m pytest -q tests/unit/test_video_playback.py tests/ui/test_video_viewer.py
& $py -c "from pixelscope.app.application import main; raise SystemExit(main())"
```

File > Open Videos opens the separate window. Select Prefix (60 for the
4K fixture, 1–600 otherwise), then Open videos. Use distinct files when
available; the file picker selects distinct paths, not repeated copies.
Run 1/2/3/4-stream 60 s 4K30 (30 fps exact: 1800 sets, no drops, near
30 measured present fps) from READY without seeking first, then close/reopen
and check seek/step, pause/resume/stop, resize/minimize/restore, close during
open/seek/play, cancellation and main exit when video is alive. Test FHD
and invalid/HDR/VFR/short source rejection, missing runtime and ordinary
image interaction before/after video. Verify paused repaint explicitly:
the frozen renderer does not draw in the Qt paint event. If repaint fails,
record it as an engine correction candidate, not a Python rendering workaround.
Report actual source count, frame counts, drops, observed performance and
any incorrect display. Run full Windows pytest before merge.

### V02f owner feedback follow-up

A working test source but rejected real source exposed the frozen bridge's
fixed operation labels being collapsed to `NATIVE_ERROR`. Preserve exact
known labels (never arbitrary path-bearing native text). For metadata or
unclassified OPEN failure only, independently inspect source metadata after
native teardown, on the worker, using ffprobe and DLLs extracted from the
same SHA256-pinned SDK into a fresh temporary directory. No PATH ffprobe or
normal playback overhead. The report is best-effort, not authoritative native
rejection detail; multi-video-stream selection, frame-level VFR and GPU errors
may remain unresolved. Real SDK smoke exercises short-prefix rejection.

Hide and retire the DXGI surface per session, keeping the old HWND alive
until native destroy. Show shutdown progress as elapsed text instead of an
opening animation on failure; Open stays disabled until completion drain and
safe destroy. Do not force native thread termination. A failed shutdown
request can be retried with Close videos. Add observational seek latency
(direction and whether the target was already verified at submission); do not
change cache budget, GOP seek policy or engine freeze in this candidate.
Owner retest: open a known accepted clip, close, open the rejected real clip,
confirm no prior frame and inspect the error/reason; reduce Prefix if reported
short. Reopen accepted clip, seek backward/forward and to an unverified
position, record displayed seek ms; repeat the normal-play regression.

### V02g — staged smartphone video input (2026-12-30)

Owner requests basic Galaxy Android 4K HDR MP4 playback before analysis.
V02f remains a draft on hold for owner-local Windows retest. Stack candidate
PRs without merging; independently review each slice and run deterministic
checks. Keep the previously qualified SDR engine binary and artifact pinned
until the combined Windows owner qualification. Do not change IQA or Handoff.

1. HDR color contract: CPU reference and D3D11 pixel shader, synthetic-plane
   Windows WARP parity; no decode/render wiring. BT.2020 NCL limited/full
   10-bit P010, BT.2100 HLG (1000-nit reference, gamma 1.2) and PQ absolute
   transfer. Fixed project preview curve maps 203 nit to 0.75 linear SDR,
   compresses highlights, converts to BT.709 and encodes sRGB. Out-of-gamut
   clipping is preview-only; not a BT.2446 compliance claim. No HDR10+
   dynamic metadata, native HDR output, or quantitative analysis.
2. Single-stream HDR GPU renderer: explicit source/frame color agreement,
   GPU-local decoder slice copy into reusable SRV-capable texture, no CPU
   readback, visible crop/chroma semantics and existing SDR path unchanged.
3. Orthogonal display rotation and auto clip length, bounded full-clip mode;
   explicit rejection of unsupported transforms, no implicit truncation.
4. Single-stream VFR actual PTS scheduling and EOF, source gap vs engine
   drop distinction, verified ordinal navigation; mixed-rate synchronization
   and reverse cache optimization are separate.
5. Integration/owner gates: actual Galaxy HLG/PQ sources (including short,
   rotated and VFR), FHD/4K, correct preview color, reopen/cancel, seek and
   60-second SDR 1–4 stream regression. HDR single-stream 4K30 target;
   multiple HDR streams and native HDR monitor output are not yet qualified.

HDR10+ is initially a PQ base-layer preview with dynamic metadata ignored.
Keep original P010 and metadata separate from display conversion. The
WARP test compares CPU and compiled HLSL using synthetic R16/R16G16 planes;
not a decoder texture/view or hardware throughput qualification.

V02g2 candidate: allow only explicit HEVC HLG/PQ BT.2020 NCL, one
progressive render source; first D3D11 frame must provide P010. Freeze
resolved stream/frame range and chroma siting (unspecified defaults to
limited/left). Reject conflicting metadata, unsupported siting, nonzero
cropping, rotation and changed texture dimensions for this slice. Scratch
P010 GPU copy uses actual decoder array slice and padded texture dimensions;
clamp sampling to visible luma/chroma bounds. Single native window swap chain
and existing SDR NRenderer are retained; no CPU readback. Diagnostic JSON
marks HDR preview. Windows candidate build and synthetic WARP parity are
required; actual P010 array copy/SRV, renderer appearance and GPU throughput
are owner gates. The old DLL pin remains unchanged. Prefix and CFR contracts
remain unchanged until subsequent slices.

V02g3 candidate: one progressive native video stream supports orthogonal
0/90/180/270-degree MP4/first-frame display matrices, including normal
translation fitted to the visible rectangle. Reject reflection, scale,
shear, perspective, malformed/conflicting or changing orientation. Accept
coded portrait up to the same 3840x2160 pixel envelope. Shader rotates in
output-to-source sampling; SDR uses capability-gated Video Processor
rotation. Existing multi-stream SDR remains unchanged. Snapshot width/height
are presentation-oriented for new single phone input; coded dimensions
remain in native source diagnostics and must be preserved for analysis.
Portable matrix/sign tests and nonuniform WARP rotation parity; non-square
actual P010/Video Processor hardware output and appearance remain owner gates.

V02g4 candidate: progressive single source with index_seconds=0 selects
bounded whole-clip playback (positive requested prefix retains strict CFR
and existing 1–4 stream benchmark). Require declared positive source duration
at most 600 s and provisional AVStream.nb_frames at most 18,000, then verify
actual decoder EOF before committing the last indexed row. Never silently
truncate known-count disagreements; unknown duration/count is an explicit
initial scope exclusion. PTS must strictly increase, source gaps allowed;
frame durations and last-frame hold are bounded (50 ms end tolerance).
Actual next PTS determines late drop, not a fixed nominal frame interval.
One verified seed at open, existing generation fencing and exact ordinal
seeks remain. SW synthetic VFR and single-frame EOF candidate bridge smoke,
portable strict CFR/VFR contracts, Windows build and WARP gates. On successful
push build of this exact source branch, publish binary plus manifest only to
`artifacts/native-video-phone-candidate/phone-candidate/`; no change to
qualified artifact or runtime hash pin until host integration and owner gate.


### V02g5 — Phone Viewer candidate activation

Default Range is Full clip (0) for a single source; 2–4 sources require a
positive Range. The native engine is unchanged in this slice. The candidate
SHA pin is deliberately distinct from the previously qualified artifact.
The exact build source is `96488365a93b39ead90e357673844d89635f3c47`;
the artifact commit is `47dd24670c0b2520996c8976ae120454cfb5465a`.
Its manifest marks GPU qualification false. Windows build, WARP and six
native contract tests passed, along with SW VFR (48 frames, 41.7–141.7 ms
PTS gaps) and single-frame EOF. No claim about physical GPU rendering or
throughput is made. Full clip uses strictly increasing PTS; no audio
playback, HDR display output, HDR10+ dynamic metadata, multi-HDR, arbitrary
display transforms or unknown declared count/duration are included.

Use the existing manually downloaded locked FFmpeg archive and SDR fixture.
Change the paths below to your local paths; no Visual Studio required.
One-time candidate staging (new runtime directory):

```powershell
git fetch origin
git switch video/v02g5-phone-viewer
git pull --ff-only
git fetch origin artifacts/native-video-phone-candidate
git worktree add --detach temp/phone-artifacts 47dd24670c0b2520996c8976ae120454cfb5465a
$py = '.\.venv\Scripts\python.exe'
$env:PYTHONPATH = "$PWD/src"
$archive = 'C:\deps\ffmpeg-n8.1.3-9-g29e619e767-win64-lgpl-shared-8.1.zip'
$v = 'E:\git\pixelscope_debug\probe-4k30.mp4'
$rt = "$PWD\temp\v02g-runtime"
& $py scripts/video_native_runtime_smoke.py --archive $archive --runtime-dir $rt --bridge "$PWD\temp\phone-artifacts\phone-candidate\pixelscope_video_bridge.dll" --video $v
```

Repeat launch (no archive download or restaging):

```powershell
$env:PYTHONPATH = "$PWD/src"
$env:PIXELSCOPE_VIDEO_RUNTIME_DIR = "$PWD\temp\v02g-runtime"
$env:PIXELSCOPE_FFMPEG_ARCHIVE = 'C:\deps\ffmpeg-n8.1.3-9-g29e619e767-win64-lgpl-shared-8.1.zip'
$py = '.\.venv\Scripts\python.exe'
& $py -m pytest -q tests/unit/test_video_playback.py tests/ui/test_video_viewer.py
& $py -c "from pixelscope.app.application import main; raise SystemExit(main())"
```

Owner gate: open the prior failed Galaxy clip with Full clip, check orientation,
brightness/color against a trusted SDR preview (not HDR measurement),
native open latency, play/EOF/seek/step, close/reopen and rejection recovery.
Test a second independent HLG/PQ source if available. Then set Range=60
for SDR 1–4 stream regression: 1800 sets, zero drops, near 30 fps.
Run full Windows pytest before ordered merge. Keep #281 and all stacked PRs
unmerged until this gate is complete.


### V02g6/V02g7 — CRT isolation and fail-closed host

Owner reported a native access violation with PySide6 loaded. The HDR candidate
workflow previously left MSVC CRT selection at the CMake default. Decision:
use static MSVC CRT consistently for the bridge, native static engine and
probe targets (Release /MT, Debug /MTd). Compile guards reject _DLL in the
bridge/engine. Neither preloading System32 MSVC DLLs nor upgrading Qt is
adopted: preload depends on machine DLL versions/search order, and upgrading
PySide6 6.4.2 requires separate PyInstaller 5.7 packaging qualification.

Independent ownership audit: pv_create/new and pv_destroy/delete in the
same bridge module; caller-owned POD/inline outputs, copied UTF-16 paths,
borrowed HWND. No STL, CRT heap allocation, FILE* or C++ exception returned
to host. FFmpeg allocation/free pairs use FFmpeg functions; COM resources use
Release. No ABI version or native struct layout change. Static CRT does not
remove FFmpeg/Windows dependencies or prove all driver behavior.

Windows CI build source `4a74a4cbbfc3784450dda1edc70436c52d7b6056`,
artifact `ed45ddc54a0d0982f3e34d0c7dd7aedf7d56dc62`,
SHA256 `a420016a835bb4fd6fcbebebef61a9032bbde34fc8be8e32bfdb7ea074857b8d`.
The candidate is committed under phone-crt-candidate/ on the existing
artifact branch (previous candidate preserved). PE direct imports audit,
Qt 6.4.2 QApplication-before-real-DLL create/snapshot/shutdown/destroy
(three sessions), six native contracts, SW VFR and single-frame EOF passed.
GPU qualification remains false.

Host: a ctypes foreign-call exception latches a sanitized
NATIVE_CALL_<operation>_FAULT before another ABI call can execute on any
handle of that runtime. Stop timer/UI actions, retain the borrowed HWND,
do not poll, shutdown or destroy an untrusted session, and do not claim
cleanup success. A normal returned native OPEN failure still drains and
destroys with independent metadata diagnostics. If a faulted native surface
remains, normal Viewer close is refused; save still-image work and terminate
the application process to restart. This is a deliberate fail-closed tradeoff
rather than risking use-after-free of a renderer. No automatic process kill.

Owner staging (new runtime directory, same SDK archive, no build tools):

```powershell
git fetch origin
git switch video/v02g7-crt-host-fault
git pull --ff-only
git fetch origin artifacts/native-video-phone-candidate
git worktree add --detach temp/phone-crt-artifacts ed45ddc54a0d0982f3e34d0c7dd7aedf7d56dc62
$py = '.\.venv\Scripts\python.exe'
$env:PYTHONPATH = "$PWD/src"
$archive = 'C:\deps\ffmpeg-n8.1.3-9-g29e619e767-win64-lgpl-shared-8.1.zip'
$v = 'E:\git\pixelscope_debug\probe-4k30.mp4'
$rt = "$PWD\temp\v02g7-runtime"
& $py scripts/video_native_runtime_smoke.py --archive $archive --runtime-dir $rt --bridge "$PWD\temp\phone-crt-artifacts\phone-crt-candidate\pixelscope_video_bridge.dll" --video $v --qt-first
```

Expect initial_state=CLOSED, qt_first=true, pass=true, destroyed=true
with the existing SDR smoke fixture. Reuse the new staged runtime on later
runs (omit --bridge), start the application with PIXELSCOPE_VIDEO_RUNTIME_DIR
set to $rt and PIXELSCOPE_FFMPEG_ARCHIVE=$archive. Run focused tests
tests/unit/test_video_playback.py and tests/ui/test_video_viewer.py, then
the earlier Galaxy HDR and 1–4 SDR owner gates. No merge before owner
validation. No IQA/Handoff edits.


### V02g8/V02g9 — Edit-list-aware actual playable count

Single Full clip (index_seconds=0) now indexes to actual decoder EOF during
OPEN, then publishes immutable actual playable sets; AVStream.nb_frames is
only an upper bound (positive, <=18,000). Accept a one- or two-frame
shortfall only with known stream duration and positive measured final frame
duration ending within 5 ms of declared endpoint; clamp the tolerated final
hold to edited duration. Reject larger differences, excess actual frames,
empty stream, unknown tail for shortfall or mismatched endpoint. Count
agreement is not proof of edit-list provenance; UI reports original and
playable counts and presentation-timeline exclusion rather than claiming
a precise container diagnosis. No fabricated/duplicated final frame.

Full clip now has a potentially longer, cancellable initial index pass
and then redecodes on playback; it retains only bounded index metadata,
not all decoded pixels. Positive prefix (including 1–4 SDR 4K performance
contract) remains progressive/one seed at OPEN. Single HDR only, unchanged.
Actual owner open latency is a required observation, not claimed to be
within the previously measured 0.5 s. Native C ABI layouts/version stay
unchanged; additive pv_get_container_sets returns original count; host
requires it and checks full index count before enabling seeks/play.

Native Windows CI (source `518dbc6a6f3f929239c3012620bece3a4c4edfee`) passed WARP,
six contracts, SW VFR, single-frame EOF, edited 12→11 and 12→10 full playback
and replay/seek, and 12→9 rejection; /MT import and Qt-first lifecycle also
passed. Independent artifact SHA256 verified. Subsequent native-branch
commits are smoke-test formatting only; pin the exact successful artifact:

- Artifact commit: `49ee58fb649d67a7dd9e276d65b8f92866f25e40`
- Bridge SHA256: `d85eb16cee67f50a807cbe308470c92e1615b2c58a21f29d51a8c7299f2e1b1c`
- GPU qualified: false

Owner staging (new runtime, previously downloaded locked SDK, valid SDR fixture):

```powershell
git fetch origin
git switch video/v02g9-edit-list-viewer
git pull --ff-only
git fetch origin artifacts/native-video-phone-candidate
git worktree add --detach temp/phone-edit-artifacts 49ee58fb649d67a7dd9e276d65b8f92866f25e40
$py = '.\.venv\Scripts\python.exe'
$env:PYTHONPATH = "$PWD/src"
$archive = 'C:\deps\ffmpeg-n8.1.3-9-g29e619e767-win64-lgpl-shared-8.1.zip'
$v = 'E:\git\pixelscope_debug\probe-4k30.mp4'
$rt = "$PWD\temp\v02g9-runtime"
& $py scripts/video_native_runtime_smoke.py --archive $archive --runtime-dir $rt --bridge "$PWD\temp\phone-edit-artifacts\phone-edit-candidate\pixelscope_video_bridge.dll" --video $v --qt-first
$env:PIXELSCOPE_VIDEO_RUNTIME_DIR = $rt
$env:PIXELSCOPE_FFMPEG_ARCHIVE = $archive
& $py -c "from pixelscope.app.application import main; raise SystemExit(main())"
```

Open the previously rejected Galaxy clip with Full clip. Check displayed
container/playable counts (e.g. 489/488), opening time, final position,
no false fault, replay and seek to last actual frame. Report any
FULL_CLIP_EDIT_DURATION_MISMATCH with independent ffprobe metadata for
further analysis; do not weaken guard blindly. Check HDR appearance
and 1–4 positive-prefix SDR playback regression, then full owner pytest.
No merge until owner verification.


### V03a — distinct-source synchronization baseline (candidate)

Owner confirmed the merged V02g12 Viewer launches with the exact pinned
runtime. The engine uses a common ordinal and normalizes each source's first
decoded PTS to zero; this is not content-based synchronization or wall-clock
alignment. Positive Range remains required for 2–4 same-size SDR clips with
matching supported nominal CFR. The existing skew/gap rejection and atomic
set acceptance remain authoritative; no new DLL, native ABI or cache policy.

- Label the actual native tile order (two side by side, three/four row-major),
  filenames, and first-frame alignment; full paths in an escaped tooltip.
- Exercise 2–4 individually generated, distinct-content SDR sources in the
  actual pinned Qt-first SW runtime, with different durations and verified
  nonzero source PTS origins. Seek, replay, end, close/reopen and failed OPEN
  remain covered by the diagnostic. Assert complete 30-set common prefix,
  zero SW drops, no GPU presents. This does not prove visual identity or
  physical GPU performance; Owner tests actual different videos.
- Continue with manual temporal offset / overlap contract only after this
  baseline. Keep multi-source Full clip, arbitrary rates, HDR multi-stream,
  pan/zoom, analysis, packaging and runtime auto-discovery separate.
- No IQA/Handoff change. No merge before applicable Owner Windows tests.

Owner: use the already staged V02g12 runtime, set a positive Range (e.g. 10 s)
and open two to four different matching SDR clips. Check tile order, synchronized
Play/Seek/Previous/Next, end and replay; the label must not imply content
alignment. Repeat the existing single HDR and still-image regressions. The
diagnostic accepts repeated `--video` arguments; use the existing archive and
runtime path, without `--bridge`.


### V03b1 — signed frame alignment (native candidate)

Owner accepted V03a (`0da268dd`; four CI workflows PASS). Stack V03b1
on V03a; no change to the application's qualified DLL pin or GUI yet.
The additive ABI v1 aligned OPEN accepts 2–4 matching SDR CFR sources and
signed integer frame offsets relative to source 0. A positive offset means
use a later frame of that source; minimum subtraction yields nonnegative
start ordinals. Example `[0,+3,-2] → [2,5,0]`. Per-source offset and span
are bounded to 300 frames. Use an explicit positive Range (1–600 s); cap
the requested count at estimated common overlap derived from each actual
video stream duration (unknown/no overlap rejected). Container count is
not taken as truth. Decode and validate the skipped CFR prefix and actual
seed before READY; index and verify each shared row before accepting it.
Unexpected EOF or gaps remain explicit faults, with no padded/stale frames.
Seek, pause, cache and play use common zero-based ordinal. New ABI accessor
returns actual seed ordinal and PTS, not presumed container position.

Existing ABI structs/symbols, original OPEN (including single HDR/VFR Full
clip), runtime pin, queue and rendering policy remain unchanged. No
arbitrary subframe offsets, VFR pairing, dynamic offset edits, HDR
multi-stream, Pan/Zoom, analysis or installation changes. Offset is an
OPEN-time contract and changing it will require a fresh generation/session.
Native Windows SW CI compares seed PTS against independent FFprobe decoded
frame timestamps, tests no overlap, seeks across the common index, and
plays the shortened common range to EOF. This is not GPU qualification.
V03b2 will bind the new API with an independently source-qualified DLL
and provide per-source controls and actual owner GPU verification.


### V03b2 — Viewer alignment controls / exact runtime candidate

Reviewed V03b2 native source `fccdf5723e03176cbe2c599ab624837502e0296b`, immutable artifact
`ab7f0ab116919d3a969a7c1d8257ddac28e9e6c4`, DLL SHA256
`ece410ffcfd7b15d13f77cff6d1b0750bdbdb0547710141ed440d04a88f958d7`. Native Windows CI passed actual seed PTS and 58-set
common overlap proof, /MT PE dependency checks, Qt-first and existing
HDR/Full clip regressions. Exact DLL bytes independently hash-verified.
The Python adapter binds both additive symbols, validates immutable offset
input and checks the returned seed ordinals against the normalized mapping.
It reads seeds once after settled OPEN, clears them at CLOSE and applies
existing session/fault boundaries. The Viewer opt-in Manual frame alignment
checkbox opens a dialog after selecting 2–4 sources; Source 1 fixed at zero.
Positive offsets use later source frames. Timeline represents the common
range, with one-based actual source frame numbers on accepted positions.
Unaligned operation uses the original ABI symbol as before; no live
reconfiguration during playback. Close and reopen to change offsets.
Owner must stage this exact new DLL in a fresh runtime directory; use
pin-derived instructions in QT_HOST.md and same FFmpeg archive.
Test matching SDR videos with offset `[0,+3,-2]` (starts `[2,5,0]` zero
based), end/seek/replay, shorter common range and no overlap rejection;
repeat zero-offset 1–4 stream, single phone HDR/VFR and full suite. No
merge until Owner Windows acceptance. No IQA/Handoff or packaging change.

Independent review P2: shifted 1 ms CFR timestamps may fail the legacy
last-row duration coverage even though all rows are verified. Corrected
in V03b2 by using count authority only in aligned positive CFR mode;
legacy and full-clip contracts unchanged. Portable quantized-PTS and gap
regression, Windows candidate build with 1000-unit MP4 timescale, and
independent re-review passed. Exact corrected DLL pin is recorded above;
intermediate V03b1 candidate must not be separately released.


### V03b3 — Viewer first-frame acceptance and responsiveness follow-up

Owner confirmed V03b2 on Windows. Keep #296–#298 stacked/unmerged.
This host-only candidate retains the exact V03b2 runtime pin and source ABI.
For Viewer OPEN, wait for successful native completion and geometry setup,
submit one exact SEEK(0), and enable controls only when a fresh generation
reports PAUSED at ordinal zero. No Python pixel path or second clock.
The initial frame is an unpaced Present (not counted as paced playback);
normal first Play starts at the next frame, so a complete first run
typically reports N-1 paced sets, plus the initial frame. A one-frame
clip replays that frame. No change to standalone/probe performance gates.
Cancel during either OPEN or first SEEK must drain admitted requests
before destroying the HWND. A prime failure is explicit, not a gray
interactive surface.

The progress bar shows runtime verification, source/decoder and seed-index
preparation (stream count), and first presentation; OPEN is indeterminate
because ABI v1 has no per-source intermediate completion counter.
During unverified SEEK show actual committed common rows versus requested
ordinal + 1; revert to indeterminate while awaiting accepted presentation.
No estimated percentage is presented as actual progress. Report runtime
verification/load separately from native OPEN and initial accepted frame,
including OPEN, in milliseconds (host-observed, includes poll overhead).
The same Viewer reuses its runtime; a new Viewer invokes load_runtime,
which checks archive hash, reads and hashes each archived dependency,
hashes staged DLLs and checks PE/module identity even when the process
already has a pinned runtime. The native decoder/driver startup and OS
cache also contribute; measure separately before changing the loader.
No new download/extraction occurs in ordinary OPEN. Production solution:
independently pinned per-DLL manifest and one process-lifetime preparation
of a trusted immutable install directory; preserve collision checks and
fail-closed integrity, with separate packaging qualification.

Qt 6.4.2 Windows warning investigation: the pinned Qt's
[qwindowswindow.cpp](https://github.com/qt/qtbase/blob/v6.4.2/src/plugins/platforms/windows/qwindowswindow.cpp)
unconditionally calls setDarkBorderToWindow on created HWNDs, even if
shouldApplyDarkFrame is false. It tries DwmSetWindowAttribute attributes
20 and 19; only if both fail does it warn. The Viewer creates native
child HWNDs for DXGI, making this a plausible repeated window-creation
warning, not evidence of a decode/render failure. Exact affected HWND,
OS build and HRESULT need Windows confirmation. darkmode=0 does not
avoid the unconditional call in this version. Do not globally silence
Qt warnings, remove the native HWND, or upgrade pinned PySide6/PyInstaller
without separate qualification. A native Qt fix or qualified upgrade
remains open; keep this cosmetic issue separate from playback.

Next priority: fast exact random seek before HDR multi-stream.
The current progressive index requires a contiguous actual decoder-output
frontier for unverified ordinals and uses exact PTS/keyframe seek (with
bounded verification and origin fallback) for already-verified ordinals.
This protects B-frame reorder, edit lists, VFR, actual EOF and per-source
identity, but a distant first seek costs O(distance) decoded frames per
source. Do not simply assume ordinal=fps*PTS. Candidate slices:
1. Instrument indexed/unverified seek p50/p95, decoded work, GOP length,
   storage and cancel; separate origin replay from keyframe and cache hit.
2. Build a fast metadata-backed presentation map for eligible MP4
   (sample timing, composition order, sync samples and edit-list mapping),
   with explicit eligibility and per-target exact decoded-PTS/ordinal
   validation after keyframe seek. Unsupported/ambiguous media falls back
   to verified progressive indexing; never accept guessed PTS as ordinal.
   Validate against actual EOF and original output ground truth.
3. Bounded, cancellable background indexing for unsupported media and
   optional reusable verified index keyed by source content identity and
   timeline policy. Prioritize playback, avoid unbounded GPU/CPU use,
   invalidate on source change. Measure 4K SDR/HDR with B-frames/VFR/edit
   lists and distinct multi-stream clips, near and far jumps; target
   common indexed/keyframe seeks under 200 ms p95 as an engineering goal,
   not a guarantee for long GOP or slow storage. Preserve 4×4K30 baseline.

Manual alignment current limitation: offsets are OPEN-time inputs to
seed ordinals, overlap extent, progressive row mapping, generation and
cache. Live mutation would invalidate accepted row identity. Next slice
after seek: expose an Align command while paused, display existing signed
offsets, apply a new generation/session asynchronously, invalidate old
cache, preserve Source 1 absolute ordinal where overlap permits (clamp
explicitly otherwise), show progress and validate the new common range
before enabling controls; allow cancel or rollback safely. Keep old
picture on cancellation only if underlying validated session is retained.
A tile right-click context action (Align this source to reference) and
per-stream stepping are future interaction work, not implemented here.
No HDR multi-stream, IQA, Handoff or package changes.

Owner check with already staged V03b2 runtime: open one SDR, phone HDR
and 2–4 distinct SDR sources without pressing Play; check correct first
frame/set, responsive progress and cancellation while opening/priming,
first Play and replay, no stale surfaces; compare first and second runtime
verification/open/first-frame timings. For distant seek, observe measured
verified rows and report latency. Run focused playback/UI tests and full
owner suite before merging. Actual Windows visual rendering and timings
are not claimed by portable tests.


### V03b4 — process-lifetime verified runtime reuse

Owner confirmed V03b3 behavior on Windows and requested that closing and
reopening the Viewer not recompute archive and DLL hashes. V03b3 retains its
existing passed owner scope; follow-up is host-only, with no new DLL or
archive pin. The previous V03b3 new-Viewer rehash behavior is superseded.

On the first successful load in a process, retain all existing cryptographic
checks: exact SDK ZIP SHA256, archived dependency digests, staged DLL hashes,
PE machine checks, trusted canonical local paths, inventory, module collision
checks and ABI binding. Only publish the process-lifetime runtime and its
identity on success under the existing lock. A new Viewer calls the same
loader off the GUI thread; the fast path uses the same canonical runtime
directory and archive, the exact DLL inventory and lightweight file identity
metadata (device, inode, size, mtime and ctime), plus actual loaded-module
collision/bridge presence checks. No further ZIP content read, PE read,
DLL hash or DLL load for unchanged files. A different path, missing/extra
file, reparse point or changed metadata fails closed; restart with the
approved runtime rather than replacing a mapped DLL. Existing same-Viewer
reuse and process-wide native fault latch remain unchanged.

File metadata is a change detector, not cryptographic proof of unchanged
contents. This is valid only under the existing trusted, immutable
installation/staging contract; no adversarial-directory defense or
disk-persistent trust cache is claimed. Restart rehashes all files.
Independent rejected-OPEN FFprobe diagnostics still verify the archive
before extracting/launching that executable; this is not normal playback
preparation. Runtime verification/load timing remains host-observed and
includes lightweight checks and polling overhead on Viewer recreation.

Regression covers first verification failure, first load failure,
unchanged reuse without a single hash or PE read, no second DLL load,
alternate path, changed inventory/archive/DLL and module collision.
Owner: launch normally with the same V03b2 pin, open one video, close the
entire Video Viewer window (not PixelScope), reopen and open the same
video. Compare runtime verification/load ms; second Viewer should use
the fast path while native OPEN/first frame still execute per session.
Restart PixelScope and confirm the initial full verification returns.
No packaging, Native ABI, IQA/Handoff or seek-policy change. No merge
until Windows validation; fast random seek remains next.


### V03c1 — exact seek warmup (native candidate)

Owner accepted V03b4 Windows runtime reuse. The immediate unverified-jump
cost is still linear in distance because actual decoded order (including
edit lists, B-frames, VFR and EOF) is authoritative. Do not replace it with
an FPS-derived ordinal or label container DTS/sample count as verified PTS.
First optimization is idle warmup: after accepted SEEK or PAUSE, wait 300 ms
without new foreground work, then let the existing exclusive decoder worker
append actual contiguous verified rows when its physical cursors are at
the verified frontier. This includes fast single Full clip and positive
multi-stream CFR (including aligned sources). No speculative rows, extra
decoder, new GPU surfaces retained, rendering, cache insertion, result debt,
generation or playback counter changes. A new Play/Seek/Stop/Close
preempts the idle generation; cancellation can leave a complete valid row,
never a partially committed row. Never seek/replay a prefix just for idle
work; invalid cursor or idle error stops warmup and leaves real foreground
requests to revalidate/recover or fail explicitly. Active playback always
has exclusive worker priority. The engine retains a bounded index (18,000
rows), not decoded image history. Idle decoding may use the available GPU
while paused; it is not a background second hardware decode session.

A partial full-clip warmup moves the physical decoder past the paused
position. For an incomplete fast Full clip paced request, explicitly
preserve/reestablish origin before prefill and bypass cache hits that cannot
restore decoder position; continue origin-aware until actual EOF validates
the complete index. Otherwise ordinary keyframe seek could lose the origin
and require replay of the entire verified prefix during paced playback.
Full verified clips still use the normal bounded cache/keyframe path.
The native C++ request carries paced intent under the mailbox lock.

No C ABI struct or export changes. Enable idle only for the progressive
render bridge Viewer; SW/HW bridge diagnostics and standalone probes
retain their default semantics. The owner publishes actual paused
indexed_sets at 100 ms intervals while the index is incomplete; existing
Viewer verified-count label updates without a fictitious percentage.
An incomplete pause without a valid frontier may still poll at 10 Hz.
Add native diagnostics idle_index_rows, idle_index_decode_work and
idle_index_failures separately from foreground decode work.
Tests: portable mailbox idle preemption/no reservation and prior contracts;
actual Windows SW dual CFR and Full clip warm index, true luma-checked
far seek with less decode work, no accepted/position/generation changes
from background work, foreground seek priority, pause/close, deterministic
partial Full clip warmup followed by playback across the frontier without
a second prefix replay. Windows /MT, existing VFR/edit-list/alignment and
seek stress remain required. GPU owner regression remains required.

This slice improves already-warmed seeks (keyframe plus exact PTS/luma);
an immediate unverified far jump after OPEN can still take linear decode
time, long GOP or damaged streams still have legacy fallback costs.
The next seek slice investigates MP4 metadata/sample-map eligibility and
bounded random-access verification without weakening exact decoded
ordinal identity. Do not promise the 200 ms target yet. A separate
host-pinning PR must reference only a source-qualified immutable artifact
after CI and independent review; V03b2 pin remains unchanged here.
No Dynamic Alignment, HDR multi-stream, IQA/Handoff or package changes.


### V03c2 — source-qualified idle index runtime pin / owner test

V03c1 Windows native PR candidate build and push build passed actual SW
idle-index exercises. On small 320x240 synthetic clips, warm seek was
5.8882 ms / 13 decoded frames (single SDR), 7.8988 ms / 26 frames (dual
distinct SDR), 31.1225 ms / 13 frames (VFR), and 31.003 ms / 21 frames
(HEVC B-frame edit list), including native probe host polling. These are
not 4K GPU latency figures. Deterministic partial full-clip warmup across
the origin boundary, all seven selected native contracts, existing
edit-list/seek stress and Qt-first static CRT lifecycle passed. Twelve
portable contracts passed locally. Independent review found the partial
full-clip origin replay risk and confirmed the paced prefill correction;
no remaining blocker. Parent #300 Ruff formatting correction synced
on native branch without changing the qualified native source.

- Source: `285e446444034fd0554ae01c01140708aa819537`
- Artifact: `d9dab2274a8f9a5d585d0a09aefc91421ee6a551`
- DLL SHA256: `c2e01708f88ac12750c5f537454665b5c71bfe82e57e1ede746355da42fc086c`
- Exact Git binary independently hashed; SDK pin unchanged, GPU-qualified false.

Owner stage a fresh runtime using the pin-derived commands in QT_HOST.md;
reuse the already downloaded FFmpeg SDK archive. Open phone HDR/VFR single
and 1–4 SDR streams with positive Range. After first frame (paused),
observe verified count growing until complete; then seek near the end and
back to start, compare `seek ... ms (jump, indexed)` against an immediate
unverified seek on a freshly opened clip. Also press Play immediately
after OPEN and during partial warmup; confirm zero drops and no frontier
stall, pause/resume/close behavior, alignment and full runtime reuse.
For long GOP and newly opened unverified targets, latency may remain high;
the cold metadata fast lane is still pending. No merges before owner
Windows 4K GPU regression / full suite and final CI. No new SDK or ABI,
Dynamic Alignment, HDR multi-stream, IQA, Handoff or packaging changes.


#### V03c2 owner staging correction

Owner confirmed V03b4 expected the V03b2 pin (source `fccdf572`, DLL
`ece410ff`) while the staged V03c2 candidate had source `285e4464`,
DLL `c2e01708`. V03c2 checkout staging and smoke passed; physical GPU
and full-suite verification remain separate. This was not a path issue.
Bridge staging and first-load hash errors now retain their stable codes
and attach trusted expected/actual hash prefixes and known checkout hints.
Unknown hashes are not mapped by prefix; all acceptance checks still use
the full pinned SHA256. The Viewer preserves host runtime error detail.
QT_HOST.md requires the actual Python import origin and checkout pin be
checked before selecting an artifact. No new DLL, SDK or re-staging is
required by this host-only diagnostic update.


#### V03c2 owner Viewer layout correction

Owner confirmed seek becomes fast after idle indexing. Each SEEK formerly
showed and hid the progress widget immediately, resizing the native viewport.
Status wrapping and variable frame/clip/alignment text could also change
the layout during frame comparison. Reserve a fixed-height progress slot
even while hidden and a two-line status area; ignore content-driven width
hints for status and frame information. Keep complete text in hover tooltips
and allow status selection. Opening and first-frame priming still show
progress immediately. Ordinary seeks keep the settled status and hide the
progress bar for the first 250 ms; longer seeks display real committed-index
progress or indeterminate waiting, then hide without resizing. No redundant
range/format/value or unchanged label updates. No native polling, seek,
decoder, DLL, SDK, ABI, or runtime pin change.

Owner-local Qt regression drives fast frame steps and slow indexed/unverified
seeks with an injected clock, including long metrics, excluded-frame text and
error details. It checks exact window, viewport, child surface, timeline and
status geometry across transitions. Windows GUI verification remains
required: after index warmup, step next/previous repeatedly, seek far, and
check that the video and timeline do not shift. No new artifact staging.


### V03c3 — runtime startup overlap and source-pinned SDK DLL hashes

Owner proposed eliminating repeated first-use ZIP hash/decompression and
overlapping runtime-only preparation with the file/alignment chooser.
The exact SDK archive SHA256 (3e47bda1...) was independently verified and
its seven DLL names and complete hashes extracted into runtime.py. CI
must match the whole inventory and every hash against the same pinned
ZIP, including the ZIP's own full SHA256. Normal load verifies every
staged DLL's full SHA256, inventory, AMD64 PE and module paths directly.
The ZIP is still required for staging and rejection diagnostics; the
archive path/metadata identity checks remain, but ordinary load does not
read ZIP contents. Staging and rejection diagnostics retain strict archive
validation. No runtime trust is derived from mutable staging manifests.

Start a single worker before showing the file chooser (or alignment
dialog), only when configured and not already loaded/preparing. Explicit
file or alignment cancellation retains the worker/result outside active
OPEN, with no native session or pending timer. Adopt it only after valid
source selection; a different runtime path is rejected. Failure is
deferred to an accepted open. Viewer close cancels queued or drains
running preparation safely; never create a session on cancel/close.
Record actual worker verification/load ms and residual wait after
selection separately. The UI geometry correction from V03c2 is preserved.
No native, DLL/SDK pin, packaging or IQA/Handoff change. Owner checks
first use on a fresh app process, cancel file/alignment then reopen, and
close Viewer while preparation runs. Retain existing runtime smoke and
physical GPU merge gates.


### V03c4a — cold seek packet-map eligibility / independent oracle (draft)

Do not infer an ordinal from FPS or from FFmpeg's public MOV index DTS.
Before adding an unverified-target fast lane, audit ordered demux packet
PTS, DTS, file byte ranges, key candidates, durations and the presentation
interval against full sequential decoded best-effort PTS. This is a
diagnostic experiment using the pinned FFprobe, not an application or
native runtime dependency. No production navigation, decoder, cache,
rendering, ABI or DLL pin change.

`native/video_probe/cold_seek_sample_map.py` preflights bounded single-video
MOV/MP4 H.264/HEVC with progressive field order and known sample count,
tracks presentation PTS independently of decode order, rejects ambiguous
PTS/DTS, missing fields, invalid/overlapping packet ranges and unsupported
edits, and allows at most two explicitly discarded trailing samples.
For leading open-GOP B pictures, use the previous backwards key candidate.
The key flag is not proof of independent decode or a closed GOP; report
packet-distance estimates rather than measured decoded frame counts.
Report metadata and packet scan times separately (packet scan reads
encoded payload, not just the MP4 sample table). An optional sequential
SW oracle compares all PTS through decoder EOF; disagreement is ineligible.
Bound sample count, clip duration, process time and JSON bytes, including
the oracle. A packet scan may conservatively fall back when its packet
limit is reached. No FPS-derived timestamp or fabricated progress.

Local FFprobe 7.1.6 synthetic proof: H.264 CFR 60/60, H.264 VFR 60/60,
HEVC B-frame edit-list 96 container samples, 95 playable and 95 sequential
decoder PTS exactly matching; one discarded tail, max key candidate
distance 26 packets for the HEVC fixture. Windows CI uses locked FFprobe
and CFR/VFR/HEVC fixtures with exact oracle checks. These are not 4K
random-seek latency or luma identity measurements.

Next: derive the presentation map without scanning compressed payload
from a strictly eligible MOV sample table; test actual random-access
keyframe decode against the sequential PTS and visible luma oracle,
including reordering/edit lists and cancellation. Keep contiguous
verified rows/EOF semantics independent; any mismatch falls back to the
existing path. Do not use a provisional packet map to label a displayed
frame as verified. Preserve the approved 1–4 SDR and phone HDR behavior.

### V03c4b — native metadata-only MP4 sample table (draft)

Portable C++17 parser and standalone `probe_mp4_sample_table` have no SDK,
Win32, decoder or GPU dependency. Seek over top-level payloads and read only
bounded box headers and the `moov` payload (16 MiB limit). Build a candidate
from `stts`, optional unsigned `ctts`, `stss`, `stsz`, `stsc`, `stco/co64`,
clock boxes and a single unit-rate edit. Support one H.264/HEVC video track
with other non-video tracks, a single self-contained sample description,
and up to two discarded trailing samples. Use exact integer stream ticks,
checked 32/64-bit box sizes, version 0/1 clocks and edit boxes, bounded
18,000 samples and presentation duration 600 s, non-overlapping in-mdat
sample extents, and previous backward key candidate for reordered leading
pictures. Reject fragments, external references, multiple video tracks or
descriptions, signed CTTS, leading/complex edits, malformed/ambiguous
tables and unsupported cases conservatively. No payload scanning, pixel
decoding, production runtime integration or fallback behavior change.

The independent Python audit compares the entire table to FFprobe packet
PTS/DTS/position/size/key/discard and ordered sample/key-candidate map,
then compares all sequential decoded presentation PTS through EOF. Decode
deltas from stts are not assumed to be AVPacket presentation duration
(VFR with edit can have different media and decode extents). Audit requires
the same unmodified input file across operations and rejects changed
metadata. Report parser time and logical bytes requested (not filesystem
read-ahead or measured disk I/O), and independent demux/decode times.
Neither table nor sync-sample flags prove a closed GOP, random-access
pixels, field order, HDR validity, or a verified playback ordinal.

Local g++ C++17 warning-clean build; synthetic contracts for moov before/
after mdat, 32/64-bit chunk offsets/header sizes/clocks/edits, variable
sample sizes/decode deltas, B reorder and malformed input. Local FFprobe
7.1.6 exact table/packet/decoded equality: 60-frame H.264 CFR, 60-frame
H.264 VFR, HEVC B-frame edited 96→95, and 90-frame H.264 with interleaved
AAC/faststart. HEVC example 4,532 metadata bytes of 40,693 file bytes;
interleaved example 4,655 of 159,748 bytes. Timing observed on tiny local
fixtures around 0.1–0.4 ms, not physical GPU/4K latency. Independent review
found no diagnostic blocker; version 1 and variable table tests plus file
identity check added. CI builds the portable executable and audits the
same locked FFprobe fixtures, including interleaved audio. Next step:
bounded keyframe decode with exact PTS and visible-pixel equality against
sequential decode before any opt-in native engine fast lane.

### V03c4c — bounded cold-seek SW pixel identity (draft)

Standalone FFmpeg C++17 diagnostic `probe_cold_seek_identity` only;
no application, production engine, bridge ABI, renderer, or runtime pin
change. Read the V03c4b candidate; establish a sequential SW oracle through
actual packet and decoder EOF, requiring all packet PTS/DTS/position/size/
key/discard flags and presentation PTS to match. Hash every active byte
in all Y/U/V planes (8-bit planar or 10-bit little-endian) using SHA256;
also compare visible size, pixel format and color/transfer/primaries/range/
chroma location. Reject corrupt/interlaced/error-marked frames and bound
decoder pixel allocations (coded padding allowance) plus visible dimensions.
No lossy conversion or HDR tone mapping is performed in this diagnostic.

For deterministic randomized, boundary, first/last and mixed-direction
targets, actually seek backward using candidate DTS, flush decoder state,
validate the actual packets and every returned frame against the oracle
until the exact target. Allow a preceding landing only within a 256-video-
packet ceiling (candidate distance plus bounded reorder margin); also
bound demux packets and use cooperative deadlines with AVIO interrupt
(15 s per attempt, 120 s sequential oracle/open; not a forced decoder
preemption or cancellation contract). Report requested candidate, actual
first packet/ordinal, packets submitted, frames decoded, elapsed time,
match or reason. Any mismatch is fallback, never a verified result.
`--require-all` fails CI if any fixture trial falls back; default succeeds
only if at least one comparison verifies, and preserves fallback details.

Local FFmpeg 7.1.6 C++17 warning-clean build and strict trial results:
CFR 13/13, VFR 13/13 (single GOP; peak 60 submitted packets), edited HEVC
20/20 (peak 52), interleaved AAC H.264 21/21 (peak 32), new Main10 HLG
21/21 (peak 31, actual landing as late as sample 60). All 88 trials matched
exactly; no fallback. Pinned FFmpeg 8 headers pass syntax check locally;
Windows CI compiles and runs the same diagnostic on the locked SDK.
Independent review found no diagnostic blocker; actual landing, dynamic
coded-pixel bound and decode-error checks incorporated. Fixtures do not
prove 4K cold-seek latency, GPU output equality, arbitrary phone media,
decoder continuation after target, or cancellation. Some earlier landings
can still replay more than one GOP; short single-GOP clips can replay
the whole prefix. Future opt-in integration must protect the existing
verified timeline, cancellation and state/generation fencing, support
safe fallback and independently verify continued playback and GPU path.

Synthetic 160x96 30fps 3 s HEVC Main10 HLG fixture is generated from
FFmpeg testsrc2 (not user media); HLG transfer and BT.2020 non-constant
matrix/primaries are encoded explicitly. Reproduction (FFmpeg with libx265):

```sh
ffmpeg -y -f lavfi -i 'testsrc2=size=160x96:rate=30:duration=3' \
  -vf format=yuv420p10le -c:v libx265 -preset fast \
  -x265-params 'pools=1:frame-threads=1:keyint=15:min-keyint=15:scenecut=0:bframes=3:open-gop=0:log-level=error:colorprim=bt2020:transfer=arib-std-b67:colormatrix=bt2020nc:range=limited' \
  -color_primaries bt2020 -color_trc arib-std-b67 -colorspace bt2020nc \
  -color_range tv -tag:v hvc1 native/video_probe/fixtures/hevc_hlg_main10.mp4
```

Fixture SHA256: `8f552e72c648d2733185b6604a3b1d4a560fbfc6060ae67c1d7f489b809de434`.
The LGPL locked CI SDK only needs to decode this synthetic fixture.

### V03c4d — seek continuation, cancellation and codec reset (draft)

Extend the standalone C4c diagnostic; no engine, UI, ABI, or runtime pin
change. Verify up to 12 subsequent presentation frames without reseeking,
with all active plane bytes and color metadata matched to the sequential
oracle. For trials reaching the final playable frame, require actual
decoder and mapped-packet EOF. A failure anywhere in the trial is a
fallback, even if the target frame itself was correct.

Observed on local FFmpeg 7.1.6: the reused HEVC Main10 HLG decoder
occasionally returned a prior frame before submitting any new video
packet after avcodec_flush_buffers (4/21 HLG reuse-control trials).
This is observed behavior on that version and fixture, not a diagnosis
of every HW or FFmpeg 8 seek fault. The strict cold-seek path instead
recreates the SW codec context while keeping the opened demuxer.
Reject output before the first new packet after a seek. Retain the
flush-only control in diagnostics; its mismatch count is informative,
not a required failure on other FFmpeg versions.

A caller thread requests cancellation at deterministic packet-submission
and exact-target checkpoints; no FFmpeg resources are accessed by that
thread. No cancelled trial is accepted; detach the scoped cancel callback
and perform another cold seek on the same reader to the last frame and
EOF. The packet-budget test forces a one-packet limit and requires
recovery. These are cooperative cancellation tests, not physical
preemption or measured cancellation latency. Default mode requires at
least one matched trial plus cancellation and budget/tail recovery;
long GOP input may fail qualification even if some trials match.
Strict fixture mode additionally requires all targets to match.
Report target_ms separately from total_trial_ms (includes continuation
and possible EOF drain); both are diagnostic SW timings.

Local FFmpeg 7.1.6 C++17 strict build: 88/88 target+continuation trials,
961 matched subsequent frames, 12 trial EOF checks, 10/10 cancellation
and recovery proofs, 5/5 forced budget fallback and recovery tests.
FFmpeg 8 pinned headers syntax-check passed locally. Independent review:
no diagnostic blocker; scoped cancellation detach and separate target
timing included. Existing locked Windows CI invokes strict mode for
all five fixtures. No actual Windows GPU or app validation claimed.

Next: introduce an opt-in native worker path without treating the
metadata candidate as a verified contiguous index. Preserve the
current decoder selection, indexed timeline, queue generation, and
EOF check on fallback. Separately qualify decoder lifecycle and GPU
memory behavior before enabling the fast path in the app.

### V03c4e — native worker cold-seek shadow qualification (draft)

C++ EngineOptions opt-in only, default off; no C ABI or Python exposure,
runtime pin or production behavior change. For a single progressive
full-clip source with a valid metadata candidate matching the FFmpeg
edit-aware count, codec, time base, duration and initial decoded PTS,
run a shadow candidate only on a foreground unpaced seek beyond the
contiguous verified frontier. The original authoritative decoder, cache,
timeline, and generation queue remain intact.

On the existing decode worker, open a fresh independent native Decoder
using the same decode mode (shared existing D3D11 device for HW), seek
to candidate DTS, validate actual packets including byte extent/key/
discard flags and require each decoded presentation ordinal to be
contiguous, associated with an already submitted mapped packet and not
beyond the target. Cap the video packet work at 256 (or less with a
diagnostic override); checkpoint cancellation and time/work budget at
each decode/demux loop. At target, SHA256 all active YUV bytes plus exact
PTS, visible geometry, pixel format and color metadata; in HW mode a
diagnostic target-only readback supports NV12/P010. After the unchanged
normal contiguous path decodes the authoritative target, compare the
evidence. No candidate frame or sparse row is ever presented or cached.
Count accepted-generation shadow attempts, matches, fallbacks, packet
work and elapsed time separately from the ordinary decode work. Invalid
candidate/source change/budget or other diagnostic failure falls back
to the normal path. No additional work is performed with the flag off.

A candidate decoder constructor, FFmpeg seek/read/decode and HW
transfer can block inside one call, so checkpoints are cooperative,
not a hard deadline or measurable cancellation latency. The diagnostic
includes a second decoder allocation and HW readback; this is not
a performance-optimized path and must not be enabled by default.
Do not infer GPU resource limits, 4K latency or application acceptance
from the SW smoke. Before promotion establish a separate source-bound
sparse authority contract or keep the contiguous decoder as the sole
verified authority; do not mislabel provisional prefix rows.

Portable C++17 candidate guard tests cover reordered PTS, stale output,
unsubmitted packet, discontinuity, wrong extent, seek after anchor and
budget. Existing progressive and generation contracts pass locally.
Windows CI builds the real native engine and runs the opt-in SW
shadow test on CFR/VFR/H.265 B-frame edit fixtures, including forced
fallback, generation-cancel before publication and fresh seek recovery.
The hardware test command is intentionally owner-only:
`probe_cold_seek_shadow_test.exe --hw <eligible-video.mp4>`.
No hardware results claimed. Existing app/DLL pin and staged owner
artifact remain unchanged pending integrated candidate qualification.

### V03c4f — actual fast provisional seek, separate from verified timeline (draft)

Promote the C4e candidate path to an explicit, default-off C++ option
`EngineOptions::cold_seek_fast_preview`, mutually exclusive with the shadow
diagnostic. Single progressive full-clip eligible local MP4 only;
no C ABI/Python change. A seek beyond the contiguous verified frontier
now returns the guarded candidate itself (one cloned frame, no duplicate
prefix decode, target readback or SHA hashing). It can present via the
existing renderer, using the same shared D3D11 device. Candidate packet
mapping, submitted-packet membership, target PTS, frame format/metadata
and generation checks remain required, with the 256-packet ceiling.
A separate codec is created for each request; no unbounded decoder or
surface cache is added. Windows GPU memory and latency still need owner
qualification.

This is **provisional preview**, not an assertion about every previously
skipped decoded sample. The displayed candidate is exposed separately as
`EngineSnapshot::provisional_position`; verified `position`, accepted
count, normal playback/decode metrics, cache and contiguous index remain
unchanged. Preview attempts, accepted/presented counts, packet work,
elapsed candidate time and fallback are separate diagnostics. A later
verified presentation clears the provisional marker, as do stop/close.
Cancel before publication preserves the preceding displayed/verified
state. An ineligible/budget/mapping failure uses the original sequential
path; a subsequently discovered authoritative PTS mismatch disables
future candidates. A user may explicitly seek again to a verified row.

Play after a preview starts at that ordinal, not its successor, and
authoritatively decodes the contiguous prefix during ordinary prefill;
the first verified presentation supersedes the preview. This can still
incur delay for a distant target. No speculative rows or frame deadlines,
no skipped EOF validation, no fast provisional paced playback yet.
If no playable verified frame can be produced, existing fault policy
applies. Idle warmup remains independent and does not silently promote
a previously displayed provisional frame.

Acquire a Windows read/share-read file handle before ordinary open in
fast mode only (fixed/removable local disk rooted paths, nonzero file ID;
network drive roots are ineligible); this denies normal concurrent write/delete access to
the same disk file. Confirm volume/file identity and size/write time
across opens and candidate attempts; unsupported file identity or lock
failure means ordinary fallback. Not a claim against deliberately
adversarial path/mapping races or malicious filesystem mutation. Release
the handle after worker join and ordinary decoder destruction. Source
modification policy remains unchanged when the opt-in is off.

Native smoke target `probe_cold_seek_fast_preview_test`: CFR/VFR/HEVC
edited clips in locked Windows SW CI. Require actual packet work below
target ordinal, unchanged index/cache/verified work on preview,
backward preview, cancel before publication with old preview preserved,
verified playback from preview through actual EOF, and one-packet budget
fallback. Optional owner HW invocation:
`probe_cold_seek_fast_preview_test.exe --hw <eligible-video.mp4>`.
Local C++17 candidate-guard contract and Windows smoke translation-unit
syntax checks pass; full native build and CI pending. No app artifact,
runtime DLL pin or owner test request yet.

Before application exposure: additive atomic snapshot/submit bridge
contract, UI provisional status and step/seek semantics, GPU qualification,
and a strategy to remove the remaining Play prefill delay without
confusing provisional timing with verified presentation. No default
enablement or production 4K performance claim in this slice.

Independent review: provisional rendering now requires a previously
verified successful Present and compatible native surface storage
geometry, format, device, slice, sample count and bind flags relative to
the seed. If candidate Draw throws before Present, discard it, disable
candidate rendering for this open and reissue the ordinal via the
verified worker with a new generation; Present/device failures retain
existing fault handling. SW/HW-without-HWND tests cannot qualify
actual renderer/driver resource behavior, so render enablement remains
explicit and unqualified.


### V03c4g — additive provisional navigation bridge (candidate)

Preserve C ABI v1 layouts, existing exports and default OPEN behavior.
`pv_submit_open_fast_preview` explicitly opts a single progressive full
clip into the C4f candidate path. `pv_get_status_with_preview` returns
the verified `pv_status` and a separate optional ordinal under the same
mutex; an inactive marker always carries ordinal zero. Close dispatch,
shutdown and terminal destruction clear the marker. Legacy callers see
only verified positions/counters. Python Session binds the two symbols
as a pair, rejects explicit opt-in with an older runtime, and exposes
`Snapshot.provisional_position` and `display_position`. A completed
seek still requires a matching displayed ordinal, newer generation and
PAUSED state before PLAY; native PLAY reconciles through the verified
prefix. No Viewer default, DLL pin, artifact or packaging change.

Validation: focused Python Session unittest, additive Windows SW ctypes
smoke (separate preview and prefix, legacy status, verified play to EOF,
close and legacy reopen), and independent bridge/session review.
GPU/renderer qualification and real Windows owner performance remain
outstanding; no claim of faster PLAY prefill.

### V03c4h — Viewer use of provisional position and owner render smoke

Add an explicit default-off **Fast seek (preview)** Viewer option, restricted
to a single Full clip with a matching opt-in bridge. Positive Range clears the
option; ordinary opens never call the additive symbols. A legacy pinned runtime
continues to work with the option off; if explicitly selected against a legacy
runtime, the Viewer reports how to disable the option or use the matching
candidate (no bypass of runtime identity verification).

Priming still requires a verified first Present. A user seek settles only
after its completion, matching displayed ordinal, PAUSED and a newer
generation. The timeline and step direction follow that displayed ordinal;
the separate verified prefix/count is never inferred from preview pixels.
The frame label explicitly says Preview (unverified), including if idle
index reaches that ordinal before a verified presentation supersedes it.
The existing fixed progress row is reused after the normal delay while
PLAY reconciles; Pause and Stop remain available. No duplicate UI clock,
frame cache or hidden native work. Stop clears the active marker and reports
that the last image may remain, rather than presenting it as a current frame.
This is UI integration, not a claim of reduced verified PLAY prefill latency.

Focused Playback tests cover explicit opt-in, verified priming, stale
generation, provisional navigation and cancellation. Owner-local Qt tests
cover displayed timeline/step, option scope, measured prefill progress and
unchanged geometry. A standalone owner real-render smoke
`scripts/video_fast_seek_owner_smoke.py --video <eligible-long-local-MP4>`
uses the ordinary pinned runtime and actual Viewer; JSON reports first-frame,
far seek, previous/next, verified first-play latency, counters and destruction.
A safe verified fallback is not accepted as evidence of fast GPU presentation.
Use only after source-qualified artifact and pin are staged together.
No separate owner test request, artifact publish, runtime pin or main merge
at this stage. No GPU/Qt execution claim on the Linux implementation host.

### V03c4i — verified Play prefill and single integrated native candidate

The provisional seek still shows only independently bounded candidate output;
PLAY does not start speculative paced playback. In the opt-in paused lane,
start idle verification immediately after candidate publication and stop at
the exclusive displayed ordinal, leaving the origin decoder at its predecessor.
The existing single decode worker can then verify the actual requested frame
and prefill without replaying an already warmed prefix. The original idle
delay/unbounded warmup remains for normal verified seeks and all legacy
positive-Range paths. No extra decoder or frame cache is introduced.

Foreground generation changes still cancel queue results. In the opt-in
single-source full-clip idle lane only, a completely decoded, validated,
non-final idle row can finish its authoritative append after preemption;
this preserves the real decoder cursor. No logical position, accepted
frame, cache, presentation or playback counter advances; no partial or
unverified EOF row is committed. On failure existing cursor invalidation
and ordinary replay remain. The prefix can still be costly if PLAY follows
a cold long jump immediately; this change removes redundant work, not the
requirement to verify every not-yet-decoded frame.

Regression tests: portable idle exclusive frontier/foreground override,
native SW CFR/VFR/edited HEVC warmed-preview playback through real EOF
with exactly the remaining-frame decode work, and deterministic preemption
after a completed idle row before append. Native CI still exercises normal
legacy navigation and playback, unchanged ABI, existing renderer/CRT contracts.
Owner diagnostic includes index progress immediately before PLAY. Actual
4K/HDR GPU timings and full Qt owner suite remain mandatory.

The dedicated candidate build branch `video/v03c4i-integrated-native` may
publish its exact source-qualified binary into the existing immutable
`phone-candidates/<source SHA>/` artifact directory after Windows candidate
build passes. The manifest remains gpu_qualified=false. Only after verifying
that manifest and binary hash may a final host checkout pin that exact
artifact commit. No owner build request or merge until the final pin and
docs agree; no supplementary artifact download for intermediate PRs.

### V03c4j — integrated source-qualified owner pin

- Native source: `4373db3363d09a835d2fba42b9a777cb74d55e20`
- Artifact branch immutable commit: `f074f17324996c723e1ee860c120921013af5a76`
- Bridge SHA256: `579e7bf87d58e2581ca36fee2eded1703816bdf4ae224cade62dd85d78bd2a03`
- Locked SDK SHA256 unchanged: `3e47bda1607740550141e37c0e49d1e5182b34699f15adfd137ee266d346811a`
- Artifact manifest: GPU qualification false; Windows candidate build and
  publication succeeded, exact 480768-byte AMD64 PE bridge independently
  SHA256 verified against the manifest.

Pin source/artifact/hash in runtime.py, retain historical mismatch hints,
and verify manifest source/hash/SDK in the pinned-runtime adapter CI.
One PowerShell helper prepares or reuses a versioned directory and sets
the two process-local runtime variables in the current console. No
unverified DLL, archive substitution, overwrite or network fetch on
reuse. CI additionally exercises staging and reuse against its immutable
artifact checkout. See QT_HOST.md for the actual owner usage.

The owner should run the focused actual pinned SW smoke, actual Viewer
long single SDR/HDR (Fast seek opt-in plus normal mode), 60-second 4K
1–4 stream SDR playback including distinct sources, close/reopen and
full local pytest. The owner fast-seek diagnostic reports provisional
acceptance, display/navigation timings, pre-PLAY prefix, verified
first-play delay, drops and destruction. Physical GPU evidence and
the owner suite remain the merge gate; do not promote this build to a
production release or merge the stack before they pass.

### V03d1 — unequal smartphone comparison (new owner requirement)

Keep the original positive SDR CFR lane, and add a separate additive v1
OPEN export for 2–4 phone sources. In Viewer, Full clip with multiple
inputs selects the common range automatically; select Phone comparison
for a positive Range. A positive Range in this mode is an upper nominal
reference-frame budget, not a VFR wall-clock cutoff. The common range is
the minimum playable ordinal count, capped by that budget: every
comparison set contains one real output frame per source, with no invented
frames or source holds. Playback is paced by source 1 PTS; other sources'
PTS may differ (this is not timestamp or content alignment). The existing
manual frame alignment remains a separate SDR CFR mode.

Per-source edit-aware count predictions are checked against actual output;
if no prediction is available, bounded cancellable decode-to-EOF counts
the actual frames before reopening that source on the shared D3D device.
A limiting source must reach EOF before the final set is committed.
A count disagreement faults rather than silently truncating. Up to 600 s,
18,000 frames per source, 1–120 fps, H.264/HEVC progressive output and
4K dimensions. Mixed HLG/PQ and supported BT.709 SDR, independent rotation,
and aspect-preserving GPU-local P010/NV12 shader tiles share one DXGI swap
chain. The comparison composition is bounded to 3840 pixels per axis;
this is an SDR display preview, not HDR-native color measurement or
full-resolution pixel inspection. No audio synchronization. GPU
qualification, including performance on GTX 1650 and weaker GPU, is pending.
Existing CFR renderer and single Full clip mode remain separate.

### V03d2 — local proof navigation and playback (architecture review / next implementation)

Owner review evidence (actual Windows, previous integrated pin):
- 65 s SDR far verified seek 6.5 s; fast 0.16 s.
- M2(1) HDR far verified seek 1.86 s; fast fell back (far_provisional=false).
- After far seek (~1463/1950), backward seek ~78 ms; then first Present
  at ordinal 100/975/1400 took 0.45/4.3/6.3 s respectively. After full index
  or direct seek ~16 ms. HW mode did not reproduce this render-path delay.
- Fast preview step 140–157 ms (new codec per candidate); fast-to-Play
  still waits ~4.3 s for origin reconciliation.

Diagnostic packet map now permits unknown field order as a candidate; actual
decoded frame must be progressive (oracle checks interlaced_frame, native
checked_pts rejects AV_FRAME_FLAG_INTERLACED). Diagnostic eligibility alone
does not prove the native map eligible; retain native rejection reasons.

Implement a three-level identity model, not a weaker prefix check:
1. predicted ordinal: metadata/sample-map candidate; never accepted as proof.
2. locally verified ordinal: bounded keyframe/GOP decode with packet/source
   identity, exact presentation PTS/order and progressive output; only publish
   after all sources' local evidence agrees. Keep persistent bounded decoder
   context for nearby navigation instead of per-step codec creation. Render
   and playback use this local evidence, not global prefix completion.
3. globally verified ordinal: independently maintained contiguous index
   and decoder EOF count; background work cancellable, lower priority, bounded
   resources. Disagreement invalidates local evidence and falls back to the
   authoritative sequential path; never silently relabel displayed frames.

Current origin-aware prefill intentionally replays from origin when the
prefix is incomplete; this explains a plausible position-proportional
cost but does not establish why HW/render differ. Instrument decode,
origin replay, queue prefill, first accepted Present, and index frontier
separately before changing authority. In particular, do not merely move
the prefill stall to the first unindexed row. Do not loosen exact identity,
disable regression checks, or present predicted frames as locally verified.

Proposed owner latency gates (same 65 s 4K SDR and M2 clips, GPU/driver noted):
- Fast eligible far seek p95 <= 250 ms; warm exact seek p95 <= 100 ms.
- First accepted Present after verified/local seek p95 <= 300 ms for
  single stream, <= 500 ms for multi (report p50/p95/max); no position-
  proportional prefix replay and no mid-play frontier stall.
- Repeated adjacent step p95 <= 100 ms after warm-up; measure PREV too.
- 60 s 1–4 SDR 4K30 no drops regression; measure distinct mixed phone
  inputs separately rather than assert unmeasured 4K HDR throughput.
- Viewer-level deterministic seeded random seek/play/pause regression,
  plus explicit far 1463 -> back 100/975/1400 -> PLAY sequence at incomplete,
  then complete index; verify accepted ordinal, first real Present, no
  false READY/ENDED, cancellation and fault fallback. Include HDR edit-list,
  VFR, mixed lengths and cold/near-GOP/warm timing buckets. No GPU-qualified
  claim until actual owner Windows runs; retain exact artifact pin gate.

V03d1 is a draft implementation; V03d2 local-proof/PLAY decoupling and
latency instrumentation remain open. Do not merge or repin the owner
runtime until a matching source-qualified candidate has passed CI and
actual Windows owner tests.

### V03d1 — runtime pin correction (owner report)

The draft Viewer previously had the V03c4j pin while exposing the V03d1
Phone comparison UI. Owner reported PHONE_COMPARISON_RUNTIME_UNAVAILABLE;
the older DLL did not contain the additive export. This is not a clip
metadata rejection. Correct app pin to native source
`b5ba4633313d164a518f6a2e3beb697855aec557`, artifact
`3492e825c8f541e4b684260eadfe1454f9ddfa37`, full bridge SHA256
`abff58065e41cb3c5c998fa907212df86b9dc4727235462671a22506f376be41`.
Windows native build/publish completed; independently verified artifact bytes,
AMD64 PE and actual export. The runtime adapter now exercises unequal four
sources through the pinned DLL and Qt-first import, not just native build
output. No owner regression request until V03d2 optimization and final
integrated artifact verification. Retain previous branch pins.

Owner subsequently confirmed the corrected runtime works (2026-12-31).
This validates opening on that machine, not the pending local-proof latency
and complete GPU performance gates. Pinned Qt-first four-source SW CI passed.

### V03d2 — verified navigation cursor separation (implementation)

First address the owner-reproduced **far verified seek -> backward seek ->
PLAY** path. When the primary decoder remains at the contiguous verified
frontier, leave it there. Resolve already-verified ordinals through a lazy
second decoder on the same shared device, or reuse the current frontier
frame after exact PTS (and SW luma) checks. No speculative frame enters
the verified index or cache. Existing exact seek/backward/open-GOP fallback
is unchanged. On reaching the frontier, continue the primary decoder from
its current physical position, rather than replaying the prefix.

The extra decoder is reusable for candidate preview; every candidate still
runs an independent packet/frame guard after seek. An unverified candidate
never alters either global prefix or trusted secondary cursor. This first
change removes repeated codec open/close; it does not yet remove candidate
GOP re-decode on adjacent steps.

Source identity: acquire a read-only no-write/no-delete local-file handle
before the primary decoder opens. Check path identity before/after secondary
open; the existing demuxer holds the already-open file, so no per-frame
handle reopen. If the source does not permit the lock (including unsupported
network sources) or safe second decoder construction fails, use the original
authoritative cursor and verification path. One optional additional codec per
source, released at final verified row or close, never a third persistent
codec. For hardware, consult current DXGI video memory budget against a
conservative P010 decoder pool estimate; insufficient allocation headroom
or creation/validation failure disables the secondary path per source.
This is a best-effort limit, not a VRAM capacity guarantee.

New diagnostics: navigation_codec_opens, navigation_cursor_reads,
navigation_cursor_fallbacks, origin_replay_work, play_first_accept_ms,
play_first_present_ms (render mode only). SW CI checks bounded first
play decode work and zero additional primary origin replay when crossing
the prior frontier, using distinct 1/2/4-source clips and VFR. Candidate
regression requires a single reused codec over two preview seeks. Physical
GPU timings and resource-limit behavior remain owner qualification gates.

**Still open:** a cold unverified provisional position still reconciles
against the global prefix before Play; this implementation must not be
described as the complete local-proof playback architecture. Next: persistent
bounded GOP packet/ordinal proof, sparse locally verified row/status contract,
playback scheduling from locally verified PTS, independent/global background
verification and explicit mismatch fallback. No new owner test request or
app runtime pin until that integrated candidate passes CI.

The same candidate guard now supports adjacent forward continuation on the
persistent decoder: retain the packet and presentation cursor, allow only
the next ordinal after successful proof, reset the per-step packet bound,
and require all existing packet/PTS/corruption/geometry checks. A backward or
non-adjacent jump seeks the reusable codec and constructs a new guard.
Continuation never implies global prefix acceptance. Regression checks both
buffered and new-packet successors, reject non-adjacent/out-of-range advances,
and require one accepted native provisional continuation without a new codec.

### V03d3 native-only local-proof experiment

Stacked on V03d2. Separate predicted sample map, sparse locally decoded
proof, and authoritative contiguous prefix. A SW-only C++ opt-in experiment:
no C ABI, app pin, packaging, or phone comparison behavior changes.
For eligible single-source MP4, a bounded packet/frame guard and actual
decoded PTS prove the requested ordinal. Consecutive PLAY requests reuse
the same candidate decoder, scheduling from actual decoded timestamps.
Locally accepted positions carry a distinct C++ snapshot status, never
extend global prefix or enter the authoritative frame cache. At the final
local ordinal require decoder EOF and the same normalized edit-list tail
validation as the authoritative prefix. If idle reconciliation fails while
unreconciled local evidence remains, fail closed. If candidate eligibility or bounded
decode fails, use the existing authoritative path. A prior local/global
identity contradiction is a session fault, not silent frame relabeling.

Idle global indexing reconciles sparse rows and retires evidence after
append; it remains paused/ended-only in this experiment, not yet
concurrent with active PLAY. No additional persistent decoder beyond
V03d2's secondary cursor. CFR/VFR native SW regression keeps the global
prefix at its seed during far seek and PLAY to EOF, requires a single
reused codec and no origin decode work, and then checks independent global
reconciliation without another presentation. A deliberately small packet
budget exercises verified fallback. Portable sparse proof tests check
duplicate identity, conflicting PTS/luma and retirement.

Remaining before owner validation: integrate local proof status into the
bridge/viewer, concurrent bounded background verification, eligible phone
multi-source ordinal maps and all-stream atomic proof, GPU/HLG render
qualification, latency gates and explicit safe fallback behavior. No
new owner artifact or test is requested for this isolated experiment.

### V03d4 cooperative origin verification during local PLAY

Stack on V03d3. Keep ownership of both decoders on one worker (no third
codec, no additional thread or shared FFmpeg context). A local-proof PLAY
may interleave one contiguous origin row only when the foreground FIFO is
full. A locally proven foreground publication earns at most one spare
credit; it is not accumulated and is never available to ordinary verified
playback. The index target must precede the oldest queued foreground frame.
Foreground work always wins when FIFO capacity becomes available. The
spare row has no result reservation, never enters the cache, and does not
alter presentation or accepted-frame counts. A new command invalidates the
generation; the existing complete non-final origin row preservation rule
still applies. Idle reconciliation remains available at pause/end.

This is cooperative background progress, not a simultaneous decode-thread
architecture or an assurance that a costly individual origin decode fits
a frame budget. Native SW-only opt-in; no runtime pin, C ABI, Viewer,
hardware or multi-source local-proof behavior changes. Telemetry
`idle_play_rows` measures completed spare rows separately from foreground
decode work. Portable FIFO tests cover priority, one-credit bound, fence,
ordinary verified playback and preemption. Actual CFR/VFR SW tests cover
progress during PLAY with a cold far seek, no new generation or origin
foreground work, end reconciliation, and preempting an in-flight spare
row. Owner GPU latency/throughput and multi-source proof remain gates.

### V03d5 GPU/phone local proof and Viewer integration candidate

Stacked on V03d4. Fast seek uses a separate additive v1 local-proof OPEN
and atomic status export; legacy preview and ordinary OPEN remain intact.
Supported scope: single Full clip or 2–4 Phone comparison streams, common
ordinal range, independent color/rotation and actual source PTS. A positive
ordinary CFR Range/manual alignment is unchanged; enable Phone comparison
for fast multi-source ordinal inspection. Candidate eligibility is per
source (locked local file, MP4 sample map/demux count/time base, actual
seed); every source must qualify before all-member local publication.
Each lane reuses the resource-admitted secondary decoder and guards packet
and frame identity; limiting source actual EOF is checked, full-clip
edit tail normalized by the existing contract. GPU textures must match
the original seed/device/format/slice; no GPU readback. All members are
retained as a single non-cacheable frame set and row; one failed member
discards the entire candidate. Draw failure before Present disables local
render and retries the exact authoritative path. Present failure faults.
GPU budget failure or metadata/packet rejection falls back to verified
decode; no promise that 4x4K accelerated local proof fits GTX1650 VRAM.

Cooperative spare origin rows continue while local PLAY is active. An
in-flight idle row finishes all source members, including required final
EOF, on generation preemption, without presentation. A global mismatch
faults; paused/ended bridge polling delivers this fault or progress.
The Viewer indicates local position separately, allows immediate PLAY,
reports each resume's first accepted Present latency, and never hides
global fallback. Shutdown clears local status. No legacy status struct
layout change and no relaxed DLL hash checks.

Portable and SW tests: 1/2/4 distinct unequal sources, mixed VFR/HLG,
full and bounded comparison, atomic fourth-member conflict, local seek/
back/PLAY, exact EOF reconciliation, mid-row cancellation, bridge shutdown.
Owner smoke uses the same Fast seek option on real Qt/D3D11 and reports
far seek, adjacent steps, first Present and seek-while-playing resume
latency; a verified fallback is not evidence of GPU local proof. Actual
Windows owner performance/compatibility remains the merge gate.

V03d5 owner candidate pin (PR #318): native source
`8fcf5ec742fe532237e5fc136117f710e66133b2`, immutable artifact commit
`81d3c0ef84df1ef4da39e2199563052865e0df7f`, bridge SHA256
`0c3befde76904974cd1da6673abf8513af87f850f308f66aa3b36163dbe33ac0`.
Native Windows CI passed (push run 52913281075, PR run 52913286984);
the manifest explicitly marks GPU qualification false. The app branch
`video/v03d5-local-proof-integration` pins this exact candidate. Use
`scripts/prepare_video_owner_runtime.ps1 -Archive <existing locked FFmpeg ZIP>`
from that checkout; do not stage the artifact branch tip independently.
No native source changes are included in the pin-only follow-up.

Owner V03d5 follow-up: four simultaneous phone sources faulted at
`NAV_SEEK_OVERSHOT_OR_UNINDEXED` after pause / seek / verify / resume /
pause / seek. The existing earliest-DTS replay remains a timestamp seek,
so add bounded true cold-origin reopening for identity-locked Full
clip and Phone comparison sources after exact seek recovery fails.
This is a stability fix, not evidence of a faster fallback; unreconciled
PTS/luma/source identity and format errors remain fatal. Four mixed
sources (CFR, unequal rate, HEVC B/edit list, HLG Main10) exercise the
owner sequence and inject seek rejection, then verify recovered output
and resumed playback to EOF. New DLL must be separately pinned after CI.

Recovery owner pin: native source `0c33b5d9f070151ace2d5533424f5d02416971db`,
artifact `3aa23728558e4f9d3dcea84b5f1dd3dedcfc4bef`, DLL SHA256
`95c2213001a07a92219ca9fa29b2128322396a32804fc402194395289cb51686`.
Native push run 52921571121 passed, including four mixed-source recovery
with `origin_reopens=4`, no rejected reasons, and exact EOF. The manifest
is explicitly not GPU-qualified. Owner smoke
`scripts/video_fast_seek_owner_smoke.py --video <1–4 source paths> --recovery-cycles 12`
allows exact verified fallback and records each seek and first resumed
Present latency plus native error detail on failure. This is a stability
gate separate from the existing default fast-proof/performance smoke.

Owner recovery smoke still FAILED (four real phone sources, 482 sets):
cycle 1 far 361 seek 7125 ms, indexed 362, local false, resume 47 ms;
cycle 2 near 120 seek 500 ms, indexed 365, local false, resume 234 ms;
cycle 3 far 361 seek 656 ms, indexed 365, local false, fault during
resume, native error redacted to NATIVE_ERROR; session destroyed.
This establishes failure during already-indexed resume, not a first-seek
indexing failure. No actual GPU root cause is established. The preceding
native change appended fixed numeric seek context but the Python host
allowed only error tokens, stripping the detail. Preserve only recognized
navigation error codes, exact known nested operation labels and validated
source/ordinal/int64 PTS fields. Untrusted paths and malformed/truncated
context remain redacted. Record completed cycles and the last observed
state in smoke failures. No native changes; the existing DLL remains
pinned. Retest three cycles and report error_detail, not the full JSON.
Do not merge until real GPU recovery passes.

Owner diagnostic now reports `NAV_SEEK_DISCONTINUITY src=1 target=362
expected_pts=1085621 actual_pts=1085621`. Target 362 is already within
the verified prefix (365). The exact identity passed; the ordinal
continuity/zero-origin test rejected the read. The preceding ordinal and
specific attempt are not known. Separate exact-indexed reads from strict
index-extension proof. Indexed reads accept forward gaps between known
PTS only (same exact target, existing metadata and SW luma validation);
a gap explicitly revokes origin provenance. Unknown PTS, overshoot,
duplicate/backwards ordinal and mismatched target remain rejected.
Strict index extension retains zero-origin/contiguous validation and
reports `NAV_INDEX_ORIGIN_DISCONTINUITY`.

For Phone comparison, if every main decoder still owns the verified
frontier and secondary access is unavailable, release optional decoder
lanes and partial result, then seal the remaining common range using
those main decoder cursors and actual limiting EOF. Retry the requested
indexed read only after sealing. Cancellation can commit complete rows
without publishing the superseded target. This one-time verification
cost is intentionally preferred to discarding the only authoritative
origin on low-memory GPUs. No claim of Fast Seek qualification or
elimination of initial verification latency. New mixed-source regression
forces secondary GPU budget denial, exact target after missing known
predecessor, and strict single-source gap refusal without new index rows.

Indexed-read/origin-seal owner pin: native
`207ec33e24387c13da82f327d1b95cb51371d519`, immutable artifact
`d2930e0784c701ea6541779b78e022ebc0b5577e`, DLL SHA256
`64d0dfacef3e9b1f1173a92a0d1997b3b9ec2a4648e9d6aa331bec47d7383d67`.
Windows native CI push 52929963865 passed and published. Mixed four-source
no-spare recovery observed `origin_seals=1`, `indexed_gap_reads=4`,
no rejected reasons and completed EOF; strict gap test refused append.
Local Python video tests 61 passed including distinct strict origin
error parsing. Actual D3D11VA owner reproduction remains required.

### V03 cumulative stability checkpoint — 2026-12-31

The preceding D3D11VA owner reproduction requirement was exercised with the
pinned runtime at app source `4a486335`: four actual phone clips, twelve
seek/play/pause recovery cycles, `pass=true` on two consecutive attempts.
Independent final native and stack reviews found no remaining code blocker.
The cumulative #296–#318 stack is being integrated via main-target PR #318
rather than individually merging superseded intermediate pins. Full owner
Windows pytest and main-target CI are tracked as separate merge gates in
#318. No GPU throughput or fast-seek/resume latency qualification is inferred
from the recovery smoke. Follow-up performance work should start from the
merged stability checkpoint and measure local seek, resume-to-present,
origin sealing, distinct-source decode/render throughput and drop ratio
without weakening frame-identity or EOF guarantees.

### V03 stability re-review correction candidate — 2026-12-31

Owner cross-review reopened the merge gate. Indexed gaps now require all
earlier retry strategies to fail and a true cold reopen, with at most one
missing indexed ordinal per read and no origin proof; SW still checks luma,
HW checks exact known PTS and metadata, not pixel identity. Reopen checks
available DXGI GPU budget before allocation. The recovery injection hooks
are compiled into a dedicated test engine, not the shipped bridge.

For progressive full-clip/phone comparison, an independent PTS oracle is
created irrespective of Fast Seek. Qualified MP4 presentation sample tables
provide the PTS list; unsupported map layouts fall back to a bounded cold
software reference decode. The latter can increase OPEN latency; a source
whose identity cannot be locked or whose count/order disagrees fails closed.
Stable remote-drive identity may be used for the oracle, not for local fast
seek eligibility. Ordinary positive CFR ranges retain strict per-row timing.
The append comparison occurs before commit, including the seed, and idle
mismatch is fatal rather than silently published. The added injected missing
output regression disables Fast Seek and asserts unchanged index size.

An additive ABI counter export exposes gap/reopen/seal in Viewer and smoke
without changing the original status layout. Errors include previous ordinal
and retry attempt, and are parsed without exposing source paths. The owner
recovery smoke now includes deterministic 0–5 s paused dwell and frontier+1
targets where an unverified frontier remains; the report identifies whether
a boundary was actually exercised. The old DLL cannot qualify this smoke.
Full owner pytest is still required; no claim of defect root cause or final
resolution until new runtime Windows validation. Performance qualification
remains a later separate task.

Independent re-review found an idle EOF/count error could still park indexing
without surfacing the original fault when no sparse local proof existed.
The correction latches the original count/EOF or sample-PTS mismatch and
schedules owner fault delivery, even when Fast Seek is disabled. Injected
idle skipped output, early EOF, and extra tail regressions assert an unchanged
committed index and visible fault. Initial Windows candidate CI compiled and
ran multiple native regressions but rejected the changed error token on the
three-sample edit-list shortfall case; retain the established
FULL_CLIP_FRAME_COUNT_MISMATCH diagnostic for that full-clip failure.
The reported owner smoke frontier is a sampled position, not a guaranteed
native execution frontier; the three counters are diagnostic observations,
not evidence of GPU pixel equivalence. Re-review found no other code blocker;
new Windows CI, artifact pin and owner validation remain required.

### 2026-12-31 PR #318 recovery review candidate runtime repinned

Windows candidate build and publication run 52937630106 passed after fixing
idle-only fault-injection scheduling. The source-qualified artifact is
`0768711c6d225f1fc1e736bd9bf267f927d03496`, artifact commit `c4177323a471bbf913de96d1d1596fb240f5db56`, DLL SHA256
`fb3bdfec3ddd172be4d18e706fbad8aa3021116d2a3f5857c45ca727b80b9340` (verified directly against the published DLL bytes).
The app now pins this exact artifact. The previous
RECOVERY_COUNTERS_RUNTIME_REQUIRED owner response was caused by the historical
runtime pin still being in use after the prior candidate CI failed, not by
a video failure. Stage using scripts/prepare_video_owner_runtime.ps1 from
this app checkout and repeat the four-phone recovery smoke and full pytest.
GPU throughput, actual recovery root cause, and owner validation remain
unqualified. Do not merge before the gates.


### Network share source identity compatibility correction

Owner reported NAV_INDEX_SOURCE_LOCK on real phone files on corporate NAS
after repin a45a3541. Exact failing Win32 subcondition was not captured in the
old token. The independent append PTS oracle no longer rejects disk files
based on GetDriveTypeW(root_path), which is unsuitable for UNC server-only
roots; local-only fast-navigation eligibility is unchanged. For source
identity prefer the full 128-bit FILE_ID_INFO (including volume), fall back
to valid legacy file index only when both extended IDs are not available,
and reject a proven mismatch or missing identity. Preserve read-only share
lock and separately compare size and last-write time before/after the oracle.
Errors report source number, before/after phase, stage, Win32 code and drive
type without exposing the path. No relaxation of PTS/EOF or source identity
requirements. Unit tests cover extended ID, legacy fallback, mismatch and
unavailable ID, and path-free diagnostic parsing. Real NAS compatibility
needs owner validation; some servers may still not provide stable IDs or
permit a read-only share lock. Do not claim root cause confirmed before
observing the actual network result.

### 2026-12-31 PR #318 NAS identity runtime candidate

Owner reported NAV_INDEX_SOURCE_LOCK with four phone clips stored on a
corporate network share. New candidate keeps fast navigation local-only,
but allows the independent oracle and bounded cold origin recovery to
use a read-locked disk source with verified SMB-compatible 128-bit or
legacy file identity. Windows build, SW regression, Qt-host test and
artifact publication run 52939595118 passed. Pin native `ebb05e0a299e870afada66d72864aa876b29456e`,
artifact `d119701fc839ef71c10ce2921a481c3e75559838`, DLL SHA256
`86af1031cdbdb11c8a5af96170e3de63a93bdfa5ed530a1c2f30ba0e16cf973f` (verified against published bytes).
The prior exact failure stage was not observed. Actual NAS identity,
GPU recovery and full owner pytest remain merge gates; no merge or
performance qualification is claimed.

