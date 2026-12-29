# Execution plan: Video comparison stack (Issue #265)

Status: Active — V02 production integration candidate; Windows validation pending
Owner: PixelScope owner / ChatGPT-assisted development
Branch: `integration/video-compare` / `video/v01-foundation`
Last updated: 2026-12-23

## Goal and scope

[Issue #265](https://github.com/delphykmc/pixelscope/issues/265) contains
the product scope, stage acceptance, and independent
[plan review](https://github.com/delphykmc/pixelscope/issues/265#issuecomment-7979011410).
Provide video-only contextual timeline in the existing Files/Viewer workflow,
one/two synchronized MP4/AVI sources, zoom/ROI, precise paused-frame comparison,
and sampled Quick Scan with navigation plus CSV. Deliver only as a coherent stack.
Initial decoded comparison domain is explicitly qualified RGB8 SDR, not native
YUV/HDR/source-code fidelity. Audio, editing, automatic alignment, >2 videos,
native HDR and new saved session/Memo schemas are deferred.

## Baseline and ownership invariants

Baseline main `05bbe42a8896f9d65312681dd86fdf0cc6edac05` (0.2.2).
The repository's public extension and image contracts remain in force.
Handoff is frozen; no Enterprise work, dependency upgrade or release.

- `MainWindow.documents`, `current_comparison_documents()`, image selection,
  residency, preload, analysis and persistence retain still-image semantics.
  Typed file-catalog routing can delegate video to separate owners.
- `ImageViewer.set_document()` handles document identity, ROI/Memo and gain.
  `MultiCompareView.refresh_document()` uses that general binding path.
  Do not call either repeatedly as an implicit playback protocol.
  A narrowly reviewed frame-publication seam must preserve compatible
  physical zoom/pan and ROI without leaking old frame/gain/results.
- Mixed or >2 video selections reject the attempted selection and retain the
  previous valid selection. Preserve image context on video entry/exit.
  Disable still-only actions in video context; scope shortcuts to context/focus.
  No video frame/path may silently enter image Memo, Session or Comparison Set.
- Source revision, decoded frame identity and selection/pair request epoch
  are distinct. Verify source revisions outside the UI thread; do not claim
  file integrity from metadata alone. Immutable payloads while consumed,
  paired publication, bounded allocation including pending/in-flight/pinned
  buffers, no unbounded per-frame documents/caches.
- Exactly one owning worker per decoder; scan handles independent.
  Cancellation revokes publication, not physical blocking native I/O.
  Close defers until physical drain; no cross-thread release or GUI join.
  Use existing cooperative cancellation and explicit stale-result fences.

## V01: accuracy foundation and capability gate

### V01a — indexed contract (started)

- `io/video_index_reader.py`: reference, sequential display-order index reader
  with injected stream-open factory; reopens for backward/repeated access,
  forwards by reading/discarding, never uses header frame count or FPS, never
  repeats a previous frame on failed read. A failed read is not proof of
  clean EOF. Cooperative cancellation checks before/after native reads;
  one-thread ownership and idempotent explicit close. Caller still owns
  source identity, publication fencing and physical drain.
- `core/video_pairing.py`: explicit zero-based index pairing B = A + offset.
  Negative B or known out-of-range indices are unmatched. Unknown count is
  permitted so playback need not predecode the full video; pair is tentative
  until both decoders actually supply the intended frames. Counts passed to
  this function must be independently verified. No nominal FPS-derived PTS.
- Tests use synthetic deterministic integer payloads, not actual codec
  fixtures. This slice is not registered in production, has no actual
  OpenCV adapter and makes no supported-codec or timing guarantee.

### V01b — decoder adapter and capability probe (implemented; Windows gate pending)

Implement a read-only OpenCV adapter for the existing pinned dependency,
keeping RGB8 decoded channel order/domain and immutable frame storage explicit.
Record backend, container, codec hints, reported FPS/count as estimates and
resolution. Metadata that cannot be established is unknown. Source-faithful
color/range/orientation/bit-depth and genuine PTS cannot be inferred from RGB8.
Where source/domain is unknown, qualify comparison as decoded-domain only or
disable incompatible numeric comparisons. Do not silently resize, crop,
rotate or color-match pairs to make exact metrics work.

Build reproducible synthetic codec fixtures with independently known frame
identities/color order, long GOP and B-frames. Use sequential decode from
stream start as reference (including fixture truth, because decoder output
is not itself proof of source frame completeness). Validate candidate random
seeks against it with repeated, backward/forward and boundary requests.
Test unsupported codec, truncation/corruption, read failure, source change,
non-ASCII paths, dimensions, range and real timing availability.
Measure exact seek latency and memory across FHD/UHD local and network paths
as available. Slow sequential fallback is acceptable as a correctness oracle,
not as proof of interactive performance. If random seek remains unverified,
restrict unsupported seek or use a verified backend; do not fake frame accuracy.

V01b adds `io/video_decoder.py`: read-only `CAP_FFMPEG` capture on its
creating worker, explicit opt-out of automatic orientation, RGB8 contiguous
bytes-backed immutable frame payload, metadata-only source revision checks
at open/seek/explicit operation boundaries (no per-frame filesystem stat),
and 64 MiB RGB output ceiling after native decode. This ceiling does not bound
native codec allocations. Known unsupported layouts/geometry changes fail
closed; a false native read gives no frame, not confirmed EOF. Real PTS,
native bit depth/color/range and source integrity remain unknown.

`seek_candidate()` is diagnostic only: a successful backend set/read does
not authenticate the ordinal. V02 must use the sequential oracle (and bounded
verified-frame caching) for authoritative arbitrary-source seeks, or
explicitly qualify per-source candidate identity against the sequential
oracle; do not promote the fixture result into an exactness guarantee for
all files. Large backward seeks may be slow; show pending/cancellable state.
Index sync requires user confirmation of corresponding input sequences.

The three generated clips in [video fixtures](../../../tests/fixtures/video_v01/README.md)
carry independent frame-index and RGB patch truth. No external FFmpeg executable
is needed to run the committed fixture tests. The generator is optional and
used only to regenerate synthetic clips. The allowlisted capability probe
checks all sequential frames, all ordinals in non-monotonic order plus
repeats, out-of-range failure, and exact decoded hash equivalence. It logs
no paths, pixels or hashes; native OpenCV error messages may appear on stderr
for corrupt files. `--performance` generates short FHD/UHD MP4V fixtures
using the installed writer; writer failure is not proof of decode failure.
`--work-dir` selects an existing local or network scratch directory.
Performance values include truth/hash checks and are observations rather than
hard speed gates. Python-traced memory excludes native codec buffers and RSS.

Windows owner commands (run from this checkout, use the pinned environment):

```powershell
git fetch origin
git switch --track origin/video/v01-foundation # first checkout only
$env:PYTHONPATH = (Resolve-Path .\src).Path
.\.venv\Scripts\python.exe -c "import pixelscope, cv2, numpy; print(pixelscope.__file__, cv2.__version__, numpy.__version__)"
.\.venv\Scripts\python.exe -m pytest -q tests/unit/test_video_index_foundation.py tests/unit/test_video_decoder_contract.py tests/integration/test_video_v01_decoder.py tests/unit/test_architecture_boundaries.py
.\.venv\Scripts\python.exe -m scripts.video_v01_probe --performance
.\.venv\Scripts\python.exe scripts/check_docs.py
```

If the branch exists locally already, switch to it and fast-forward from origin.
For a network measurement, repeat the probe with `--work-dir` pointing to an
existing writable network scratch directory; share only its JSON output.
If Unicode access fails, report it (do not infer general codec failure).
The existing package uses OpenCV already and no new runtime dependency or
PyInstaller modification is made. Confirm the Windows OpenCV FFmpeg DLL
and real packaged playback in the final cumulative integration validation;
V01 source-only cannot prove a frozen executable can decode.

### V01 exit gate (before V02)

Windows CPython 3.10 + pinned OpenCV evidence establishes supported codecs,
color/domain, actual decode ordering, accurate seeking, no stale EOF, and
capability limitations; only index sync for user-confirmed same sequence
unless independently verified PTS/time-base and tolerance/gap policy exist.
Explicit offset, common valid overlap, no substituted stale or unmatched frames.
If OpenCV is inadequate, evaluate PyAV/FFmpeg and existing PyInstaller 5.7
onedir / third-party notices / corporate deployment before dependency changes.
Set evidence-based playback/seek/close/memory budgets, benchmark scene
responsiveness, and record risks of noninterruptible native I/O.
V01a alone does not pass this gate.

## Later stages

- V02: separate controller, contextual timeline/typed routing and integrated
  Viewer display. Shared clock; publish only valid matching pairs; discard
  stale and coalesce seek; overload skips paired positions. Preserve still
  image state and compatible pan/zoom/ROI. Native UI/lifecycle and performance
  validation on Windows.
- V03: paused verified pair becomes the explicit decoded numeric authority.
  Existing numeric operations with overflow-safe promotion; Difference/Gain,
  ROI, Statistics/Histogram/Pixel Inspection. Pausing freezes exact inputs;
  play suppresses expensive analysis. Cache keyed by frame and ROI/settings;
  old results must never be presented as current.
- V04: cancellable sampled scan, trend, distinct peaks and block hotspots
  mapped to original coordinates; exact inspection on jump, CSV with units,
  sampled coverage, gaps and pair offset. MAE/P95 over declared channels;
  changed-pixel ratio uses any-channel absolute difference >= a recorded
  positive threshold in 8-bit code units. PSNR peak/aggregation explicit,
  block means weighted by valid sample counts, deterministic ties/dedup.
  Unknown/unmatched samples invalid, never zero. Scan is approximate and
  may miss transients; no perceptual quality claim. Complete user guide and
  product/architecture/current-state docs plus full integration validation.

## Stack policy and validation

Each branch starts from preceding approved stack head. V01 PR targets
integration; V02 targets V01; V03 targets V02; V04 targets V03.
Record actual base and reviewed head SHAs, merge approved upstream fixes
downstream and revalidate descendants; no forced rewrite of human commits.
Keep stage PRs open and non-closing issue references. Do not merge individual
stages into integration or main. Once all accepted, advance integration to
the reviewed cumulative tip preserving ancestry, integrate latest main,
rerun cumulative gates and obtain independent final review and owner approval
for the single integration -> MAIN PR. No tag/release or premature closure.

Owner-local Windows UI/native checks, pinned full pytest and existing
packaged Windows playback smoke are mandatory before final integration.
Hosted CI remains focused/deterministic, no full pytest or Qt timing gate.
Follow existing consumed public contract notice/ack rules if applicable.

## Progress log

- 2026-12-23: Issue #265 opened, independent review conditional approval,
  review adjustments recorded in issue. Integration and V01 branches start
  from verified baseline; V01a initiated as a non-production foundation.
- 2026-12-23: V01a pure deterministic tests run using available Python 3.12
  (not target 3.10). No codec, Windows UI or packaging validation yet.

- 2026-12-23: V01b implemented and tested in a dedicated pinned Linux CPython
  3.10.22 / numpy 1.24.4 / OpenCV 4.8.1 environment. Three 320x240 codec
  fixtures each verified 48/48 truth and 51/51 seek matches; 24-frame
  FHD/UHD MP4V probes each verified 24/24 truth and 27/27 seek matches.
  Observed FHD sequential decode+hash+truth 55.853 fps / seek p95 55.719 ms;
  UHD 12.385 fps / seek p95 209.707 ms; Python-traced allocation peaks
  18,663,643 and 74,650,843 bytes, excluding native RSS. Synthetic single-source
  results do not establish production dual-stream real-time playback.
  Windows/native package qualification remains outstanding.
- 2026-12-23: V01 PR #266 owner reported all requested Windows checks
  passed; three hosted CI checks passed. No raw local performance report was
  supplied. Packaged cumulative qualification remains a final gate.
- 2026-12-23: V02a draft introduces a worker-owned indexed playback session,
  bounded retained-frame LRU, latest-request scheduling, paired publication,
  and opt-in private existing ImageViewer adapters with timeline, step,
  offset, physical zoom and ROI. The isolated panel is not yet reachable
  from the production Files dock. V02b must implement typed routing,
  still-state isolation, action gating and window lifecycle before V02
  owner UI acceptance. No frame-accurate PTS or real-time guarantee.
  Independent V02a review found P1 source-revision adoption after a failure
  and P2 alignment confirmation changes during play. Corrections preserve
  epoch revisions across decoder reopen, latch source invalidation until
  explicit reselection, revoke pending playback on confirmation removal,
  and refresh the decoded ordinal status. Independent re-review found
  no remaining V02a blockers. Focused video tests include revision change,
  single playback, source replacement and deactivate/reactivate (38 passed).
  V02b production routing and native gates remain.

- V02b: explicit File > Open Videos, video-only direct drops (Files and
  presentation), and typed Files rows route to a lazily created private video
  panel in the existing central stack. Image discovery/folder registration
  remain still-only. Mixed and >2 video selections are rejected; A/B order
  follows explicit opening or additive selection. Return to images restores
  the previous still selection, layout/zoom/ROI and dock visibility; choosing
  different still rows uses ordinary image selection semantics. Video rows
  are not included in image catalog, image Session, Memo or analysis payloads.
  Still-only actions/shortcuts and docks are isolated in video context.
  Pending image registration/restore/quick-compare intent is revoked on video
  entry. Explicit reopen renews the source epoch. Close is deferred until the
  decoder worker physically drains; pre-video dock visibility is persisted.
  Native decoder blocking calls remain noninterruptible. No timestamp sync,
  real-time guarantee, video persistence or analysis yet.
  Independent V02b review identified Memo temporary docking clearing ROI,
  same-source reopen not renewing its epoch, and possible still Gain
  shortcut leakage. Corrected and re-reviewed (no remaining blocker).
  Linux offscreen broad focused run: 104 passed; extension-contract 53
  passed; final panel/selection targeted rerun 6 passed. Native Windows
  gestures, real clip performance and packaged playback remain unverified.

### V02 Windows owner acceptance (PR #267)

From the repository root, use the pinned CPython 3.10 environment and local
source import. Do not merge the stacked PR.

```powershell
git fetch origin
git switch video/v02-viewer-playback
git pull --ff-only origin video/v02-viewer-playback
$env:PYTHONPATH = (Resolve-Path .\src).Path
.\.venv\Scripts\python.exe -c "import pixelscope, cv2; print(pixelscope.__file__, cv2.__version__)"
.\.venv\Scripts\python.exe -m pytest -q tests/unit/test_video_index_foundation.py tests/unit/test_video_decoder_contract.py tests/integration/test_video_v01_decoder.py tests/integration/test_video_v02_playback.py tests/ui/test_video_v02_panel.py tests/ui/test_video_v02_selection.py tests/ui/test_p1c_empty_state.py
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pixelscope
```

For the first local checkout use `git switch --track origin/video/v02-viewer-playback`.
Manual checks:
1. Open a still pair, choose Multi View, zoom/ROI and open Memo/Plots. Open
   one video via File > Open Videos, then return to images: still selection,
   ROI, zoom/layout and dock visibility should be restored. Temporary picks
   follow existing Files selection invalidation rules.
2. Open the synthetic MP4/AVI pair in tests/fixtures/video_v01, confirm
   Same sequence, play/pause/step, drag the timeline, set B offset ±2;
   inspect the displayed A/B ordinals. Ctrl+drag ROI, zoom/pan and step
   again. Check the pair is never labeled as timestamp synchronized.
3. Drop a video on Files and the viewer; select a single row and CTRL-select
   a second video; attempt an image+video or three-video selection and verify
   the prior valid selection is retained. Removing a row must not delete its file.
4. Play/seek and switch rapidly to another video or image; close during
   pending decode. Window stays responsive until the worker returns,
   then closes. Video-only files are not included in still Session/Memo.
5. Repeat with ordinary local and network MP4/AVI, FHD/UHD if available:
   report practical startup, seek and play smoothness and close latency
   observations (no source paths or confidential image content). Large
   backward seeks still rely on the sequential decoder; no hard FPS target
   or native PTS accuracy claim. Faulty/unavailable frame must be explicit.

### V02c — playback engine stabilization (same stacked PR, before V03)

Owner feedback: 4K/30 playback stutters, drag/drop and slider feel slow,
dual Play is not obvious, paused pan/zoom works. Owner requested engine
optimization first; dedicated non-modal video window and explicit paused
frame analysis are deferred. No main/integration merge.

- Persistent, bounded single-slot paired presentation producer; absolute
  monotonic clock rather than scheduling a new exact request every frame.
  When behind, skip presentation ordinals together (up to four extra per
  decode); native intervening frames still decode and validate sequentially
  without RGB conversion. A/B publish atomically with exact ordinal offset.
- Concurrent A/B decode, one owner per native reader, shared 96 MiB retained
  frame cache budget split across readers. Cooperative cancellation revokes
  publication immediately; physical decoder return is still required.
- Slider drag coalesces to a single exact seek on release; explicit pause
  revalidates and settles the committed frame. Unavailable next playback
  frame retains last presentation with an explicit status; explicit failed
  seek clears it. No analysis contract for the retained terminal preview.
- Preserve original RGB and physical zoom/ROI; avoid redundant same-shape
  rect and ROI geometry updates. Clarify the pair confirmation requirement.
- Observational Linux offscreen MP4V probe (Python 3.10.22, OpenCV 4.8.1).
  Publication FPS is not actual native paint FPS. Synthetic clips and four
  seeks per scenario are too short for statistical throughput claims.

| 24 fps, 24 frames | Before pub fps | V02c pub fps | Before seek p95 ms | V02c seek p95 ms |
| --- | ---: | ---: | ---: | ---: |
| FHD single | 22.10 | 23.93 | 30.49 | 32.68 |
| FHD pair | 22.65 | 23.90 | 95.87 | 73.30 |
| UHD single | 22.52 | 18.42 | 259.09 | 151.81 |
| UHD pair | 14.57 | 15.83 | 794.60 | 436.97 |

30 fps, 48-frame V02c run: FHD single/pair 29.91/29.74 fps, UHD
single/pair 7.80/12.75 fps, respectively. UHD single/pair publication
skips 33/26 of 47 progressed ordinals; seek p95 818.32/1250.12 ms.
There is no established UHD realtime improvement; the short 24 fps run
even shows single-stream regression. Decoder thread cap and reduced
display-preview experiments were not retained after observed regressions.
Windows validation and further 4K profiling are required before V02
acceptance. Direct drop registration is not separately optimized or
measured here. Long-GOP distant seeking remains sequential exact decode,
not verified native random access. Hardware decode and display pipeline
optimization remain open candidates, not enabled changes.

Owner diagnostic (scalar only, synthetic local clips, no file paths):
```powershell
.\.venv\Scripts\python.exe -m scripts.video_v02_playback_probe --frames 48 --fps 30
```

Repeat the existing Windows acceptance checks, with special attention to
single/pair 4K30, slider release latency, pause/step exactness, source
replacement, and end-of-stream. Report CPU/GPU utilization and subjective
smoothness separately; do not infer native paint FPS from the probe.
Do not advance to V03 on these Linux results alone.

Independent re-review found no engine-semantic blocker and explicitly
withheld UHD performance approval. Its pending-seek-during-slider-drag
comment was addressed by retaining the thumb while dragging, with a
deterministic UI regression test. Linux pinned focused run: 83 passed;
final panel rerun: 4 passed (includes the new regression); extension
contract: 53 passed; Ruff and mypy passed.

### V02d — isolated native engine qualification (2026-12-29)

Owner redirected V02d to the standalone C++17 FFmpeg/D3D11VA engine under
`native/video_probe/` before any Viewer integration. The earlier V02a–c
Python/Viewer assumptions above describe historical candidates, not this
native engine's product readiness. See #268 and #269–#273 and Issue #265
for staged owner test/CI evidence. No change to #267, main, image or IQA
contracts. The direct-file artifact branch is a test distribution, not a
release or source integration branch.

- Owner-qualified V02d-9 source `11784baf`: generation FIFO depth 2,
  exact prefix PTS navigation, and cache of at most two accepted frame
  sets (logical 128 MiB budget, not a total VRAM bound). Owner reported
  1800 sets, 29.9999 submission fps, zero drops, target true; reverse
  step 546.8299 to 1.4238 ms, forward 565.8873 to 555.6034 ms, jump
  1102.1787 to 1084.1279 ms, cache peak 99,532,800 bytes. Navigation
  timings are a small scripted observation, not a statistical guarantee.
- V02d-10 scope: source-level C++17 static engine API, PImpl owner-thread
  boundary, borrowed HWND, explicit Ready/Seeking/Playing/Paused/Ended/
  Faulted/Closed states and repeated failure/reopen/stop/close validation.
  Preserve original decode/index/render algorithms, cache limits and
  absolute-PTS pacing. Worker never owns the HWND or invokes host callbacks;
  cancel revokes publication, close waits for the worker before releasing
  GPU/decoder resources. Host/UI integration must schedule blocking open and
  close off the Qt event loop on a dedicated engine owner thread; no hard
  timeout for blocked native I/O or driver, no forced worker termination.
- Validation: portable lifecycle state contract and hosted Windows SW
  integration; physical GPU owner must exercise same-HWND swap-chain
  recreation, stop/close in-flight, repeated open, exact navigation and
  integrated 1–4-stream 4K30 plus prior independent N-stream regression.
  See the native probe NAVIGATION.md for commands and source API contract.
  No Python/UI, A/B, analysis, Enterprise/IQA, Handoff or release changes.
  Keep stack drafts unmerged pending owner qualification and later final
  cumulative integration. Random seek/startup indexing optimization,
  stable C ABI/Python binding, resize and source-change policy remain open.

- V02d-11 (stacked on V02d-10): standalone Windows x64 C ABI DLL and host
  probe, dedicated engine owner thread, eight queued and sixteen outstanding
  commands with explicit completions, cooperative shutdown, and standalone
  ctypes SW smoke. Existing source and artifact branches remain separate;
  artifact publisher is handed off to the bridge workflow. No production
  Python UI, A/B, analysis, Enterprise IQA or Handoff changes. Real GPU 4K
  60-second native/preview qualification and regression remain owner gates.

- V02d-12 (stacked on V02d-11): owner reported expected bridge playback values,
  but a longer apparent stall at opening and ending. Independent Qt child HWND
  host separates single open/play/close from the retained lifecycle stress test.
  Measure host-observed first frame, per-phase event-loop intervals, wrapper
  overhead, close/shutdown and cooperative OPEN cancellation. Fixed native
  render composition and bounded playback remain unchanged; owner must check
  actual Windows GPU rendering, resize, heartbeat and cancellation. Temporary
  hosted SW diagnostic has no real-time/geometry gate. No production UI, audio,
  A/B, analysis, Enterprise IQA or Handoff changes. No merge before qualification.
