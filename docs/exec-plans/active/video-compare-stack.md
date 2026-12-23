# Execution plan: Video comparison stack (Issue #265)

Status: Active — V01 kickoff; backend capability unverified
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

### V01b — decoder adapter and capability probe (pending)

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
