# Execution plan: Issue #257 Core interactive performance

Status: Active (W00–W06 candidate; merge gates pending)
Owner: ChatGPT-assisted implementation
Baseline: `af276ad5060a1b992284d0af656a6edeecf75aa9`
Last updated: 2026-12-21

## Goal and invariants

Independent ready-tile presentation, no duplicate network reads for resident
ordinary sources, responsive ROI/zoom/pan/point interaction while I/O and
analysis are outstanding, and cache-first incremental analysis. Preserve
source generation, exact numeric/ROI/export semantics, native RAW/YUV
interpretation, worker cancellation and Qt ownership. No public extension
contract, Enterprise, Reference feature, or frozen Handoff changes.

## W00/W01 first slice

A real Qt integration regression gates one genuine synthetic PNG read on a
threading Event while the other foreground worker completes. Baseline
reproduces a successful RAM decode with no first-frame paint until the peer
read is released. The gate is an explicit ordering fixture, not a latency
threshold. The candidate binds a matching visible pending tile on early success,
without running the full comparison selection transaction. The final batch
render/analysis path is retained. A partial-ready layout no longer keeps
navigation synchronization suspended until all reads complete. An already
rendered peer acts as the linked zoom/center anchor where available.

Tests cover both completion orders, a resident A plus a real Ctrl-click on B,
Qt event-loop progress and zoom while the read is gated, zoom preservation
after the final read, and one read per selected source. The paint signal is
an actual Qt paint observation, not a claim about physical scanout.

W01 is intentionally a review-sized slice: partial-error publication,
remaining single/split/reopen/cancel edge cases, full source-by-source
analysis scheduling and selection-independent analysis are not claimed complete.

## Subsequent work

- W00: extend allowlisted diagnostics for GUI lag, read/decode/Stat counters,
  metadata I/O, queue/compute/render phases, Memo, cache hit/miss and timeout.
- W01: verify failure/cancellation/reload and native format lifecycle.
- W02: remove fixed 140 ms delay on committed requests; coalesce duplicate
  requests without delaying cache hits; schedule missing per-image results and
  fence stale publication. Do not export an incomplete comparison.
- W03: incremental table/curve/legend updates; isolate view-only changes.
- W04: real Ctrl-drag/ROI/point tests while analysis is gated; audit Memo
  path resolution and verification without weakening attestation.
- W05: run integrated synthetic Linux Qt coverage and authoritative owner
  Windows local tests. No full suite in hosted CI.

## Validation limits

Synthetic offscreen Linux verifies causal worker/UI ordering, not Windows
DWM paint, native input/COM behavior, actual SMB latency or driver performance.
The local environment uses a non-pinned Python/Qt/NumPy setup with existing
PySide disconnect warnings. Owner Windows CPython 3.10 full pytest and
network-drive smoke remain mandatory before merge. Do not publish private
paths, raw logs, images, or internal measurements.

Observed local validation (normal GC): baseline failed the gated first-frame
assertion; candidate passed the three gated scenarios. Combined focused run
passed **99 tests** (114 warnings from the non-pinned local environment):
`test_issue257_progressive_loading.py`, `test_source_residency.py`,
`test_open_images_registration.py`, `test_multiview_arrangements.py`,
`test_p1d_multiview_polish.py`, `test_preload_promotion.py`,
`test_preload_runtime.py`, `test_w04_review_view_state.py`.
Changed-file Ruff checks/format and documentation contract passed.


## W02/W03 second slice

Committed selection, ROI and Histogram bin changes now coalesce in a zero-ms Qt
event-turn timer, with no preparing/busy flash before a cache lookup. Explicit
navigation can flush the queued request. On a miss, retain exactly one
submitted comparison worker until its terminal signal, even across clear and
cooperative cancellation; only the latest pending request is rescheduled.
A valid cache hit can publish while the superseded worker retires. Errors and
results from cancelled/stale workers cannot overwrite current presentation.
Ordinary and native YUV paths share the same scheduling gate and retain their
native computation/cache keys. In-flight partial per-image result retention
and progressive analysis publication are not introduced; completed per-image
cache entries continue to be reused.

Statistics and image-summary cells now update in place. Histogram plots with
unchanged source/channel/legend topology retain their curves and hover
objects; unchanged immutable arrays and display settings reuse projected data,
changed data use setData, and only topology-changing plots are rebuilt.
Unchanged axes, ranges and retained plot layout are not rescheduled. Full
Pivot incremental layout and overlay topology-level curve reuse remain future
work; the existing complete-request token and export fences are retained.

### Synthetic evidence

Three scheduler conditions (two gated) and one rendering reuse condition cover
resident accumulation, 20 committed ROI changes while a worker is held,
clear/reselect, stale errors, cache publication before old-worker exit,
curve/cell identity and data parity. Existing fixed-delay tests now assert
zero interval, event-turn deduplication and no preparatory progress rail.

A synthetic offscreen panel-only probe used two 512 x 512 uint16 RGB arrays
with values in 0..4095, two fixed 200 x 200 ROIs, 20 warmed alternating
requests per process, Qt event processing and published token completion.
Baseline p50/p95/max: 174.679/179.222/183.121 ms; second slice:
19.847/23.195/24.093 ms. Both performed zero Stat calls on those revisits.
This measures local analysis-panel completion, including the removed fixed
delay, not Windows or network I/O or physical scanout.

Final combined Linux normal-GC focused run: **117 passed, 381 warnings**
(non-pinned dependencies, including existing PySide disconnect warnings).
The selection covers issue257 scheduler/progressive loading, request dedup,
Histogram first paint and P1b Histogram, W02b presented analysis, W07 Pivot,
P4e Export/review regressions, Memo ROI workflow, native YUV semantics and
production composition, primary style, source residency and ROI cache.
An additional numerical/native core run passed 73 tests (one environment warning).
Changed-file Ruff check/format and documentation contract passed.
Local non-pinned mypy reports the same 16 errors on baseline and candidate;
official CI and Windows owner tests remain pending.

Still open: full I/O/GUI lag diagnostic allowlist, partial loads/errors and
analysis edge cases, per-source in-flight results, Pivot updates and complete
overlay/layout-only diffing, real Ctrl-drag/point integration and Memo
network-path audit, and native Windows/SMB acceptance.

## W04 third slice: resident multi-view interaction

Two actual synthetic uint16 PNGs (12-bit-range and 16-bit-range samples)
are decoded and both first-frame paint notifications observed in the
production-composed MainWindow. Actual Qt viewport press/move/release
events reproduce the missing ROI commit when Ctrl is released before the
mouse button. Latch the gesture at drag start and clear at finish. The
candidate also commits a new ROI in the other tile while the first ROI's
Stat worker is held, receives a Qt timer turn, zooms, pans, and samples
both native pixel values before releasing the worker. It publishes only
the latest ROI, reuses the cached result on revisit, and repeats Single/
Multi transitions without decode or Stat calls or GUI source metadata
probes. Repeated cursor moves on the already active tile no longer
rebuild action state.

Memo capture stages the lexical loaded path without a filesystem probe;
the worker resolves the canonical path, hashes, verifies and freshly
decodes native content, then checks resolution again before commit.
The GUI fences exact retained document identity, generation and lexical
path. Cache-only Statistics publication emits a separate notification
queued to Memo, without changing analysis-worker terminal semantics.
A two-source warm ROI Memo test verifies worker-only source resolution,
captured native Statistics and both crops. Historical source reopen,
explicit registration and preload canonical-path checks are outside this
slice; Memo attestation still intentionally performs source I/O.

### Resident workspace diagnostic

`scripts/issue257_resident_benchmark.py` generates two seeded synthetic
PNGs per bit range and measures first paint/analysis, new and warm
200 x 200 ROI, and repeated Single/Multi transitions in the full
workspace. It emits only allowlisted scalar timing, completion, counter
and timeout fields on stdout; fixture paths and runtime metadata are not
part of that output. Use `--fixture-parent` to generate disposable synthetic
fixtures on an authorized drive. Event gap measures intervals between 5 ms
Qt timer callbacks, not OS input latency or an absolute event-loop lag
percentile. ROI actions in the benchmark invoke the MainWindow committed
ROI handler; the separate regression exercises real Qt input events.

Synthetic FHD, eight ROI operations per phase and sixteen layout changes
per bit range; compare #256 merged tree
`934d1ad6ae487beaa23765d42150e9a708290c6a` against the stacked candidate.
Settled p50/p95 in ms:

| Phase | 12-bit-range baseline | 12-bit-range candidate | 16-bit baseline | 16-bit candidate |
| --- | --- | --- | --- | --- |
| New ROI | 200.923/208.670 | 35.469/39.277 | 213.074/234.568 | 31.942/45.820 |
| Warm ROI | 196.050/205.724 | 23.220/28.929 | 194.559/202.239 | 22.226/24.385 |
| Layout | 21.601/29.576 | 17.937/41.647 | 17.073/25.108 | 14.116/17.146 |

Both runs completed every phase, two initial decodes per bit range,
zero further decodes, sixteen new ROI Stat calls, zero warm ROI/layout
Stat calls, and no eviction. Each had 18 cache entries, 16 hits and
18 misses per bit range. First-load and layout tail timing varied;
12-bit layout candidate p95 regressed in this run, so no definitive
layout or SMB improvement is claimed.

Local normal-GC Linux targeted UI: 129 passed, 277 existing/non-pinned
environment warnings. Summary allowlist and W09b guards/workflow unit
run: 16 passed, one environment warning. Baseline gesture commit failed
the actual viewport test; candidate passed. Owner Windows native
interaction, FHD/UHD/network-drive comparison, full suite and review
remain mandatory before merge.

Windows (PowerShell, from candidate checkout):
```powershell
$env:PYTHONPATH = "$PWD\src"
.\.venv\Scripts\python.exe -m pytest -q tests/ui/test_issue257_resident_interaction.py
.\.venv\Scripts\python.exe scripts/issue257_resident_benchmark.py --size fhd --repeats 8
.\.venv\Scripts\python.exe scripts/issue257_resident_benchmark.py --size uhd --repeats 8 --fixture-parent "X:\authorized-test-folder"
```
Use only an approved writable fixture directory, never production data.
Share only approved scalar summary if permitted; stdout is the summary,
stderr may contain application messages. No private paths or owner
measurements are posted externally.

### W04 correction: prioritize a burst of distinct pointer ROIs

Owner clarification: repeat drawing different ROIs while holding Ctrl,
not exact-coordinate cache revisits. The previous W04 test had only two
gestures separated by a wait. A new regression holds an obsolete Stat
worker, starts the next drag, releases the worker while the mouse is still
down, then sends twelve more distinct viewport gestures without waiting for
Stat. The preceding #260 candidate failed because the obsolete result
rendered while the next ROI was being drawn. The test also checks the
default pyqtgraph mouse rate limit, lost mouse grab, click without drag,
double-click press with release-only movement, clear during a gesture,
and final-result-only numerical publication.

The ROI-specific viewport input path now owns Ctrl-left press, move and
release without relying on the scene's hover/move rate limiter. Ordinary
Pan, Shift line selection, and non-Ctrl double-click remain scene-owned.
On pointer press, interrupt pending comparison work and cancel an obsolete
worker; suspend analysis submission until pointer release. Preserve the
previous committed ROI when a gesture is aborted. New ROI overlays still
commit immediately. Single-image pointer releases, numeric ROI edits and
other analysis requests retain event-turn scheduling. Only multi-image
pointer release uses a precise **24 ms** idle window: a new press interrupts
that window, so short gaps between gestures do not compute/render each
intermediate two-source Stat. This is not the old global 140 ms delay.
An explicit flush may bypass the window. Re-evaluate the interval using
owner Windows interaction evidence, not cache hit rates.

The extended scalar benchmark uses real viewport events at absolute
scheduled deadlines, without waiting for analysis between distinct ROIs.
It reports committed/distinct counts, event handler duration, deadline
lateness, last-release-to-settle duration, and decode/Stat counts.
Synthetic comparison at 40 ms per gesture, 20 gestures, local Linux:

| Case | Committed | Stat calls | Input lateness p95 (ms) | Final settle (ms) |
| --- | ---: | ---: | ---: | ---: |
| #256 FHD 12-bit range (140 ms) | 20 | 2 | 1.430 | 207.368 |
| #256 FHD 16-bit (140 ms) | 20 | 2 | 1.271 | 213.556 |
| 24 ms candidate FHD 12-bit range | 20 | 2 | 1.305 | 52.309 |
| 24 ms candidate FHD 16-bit | 20 | 2 | 1.252 | 56.136 |
| 24 ms candidate UHD 12-bit range | 20 | 2 | 1.636 | 52.261 |
| 24 ms candidate UHD 16-bit | 20 | 2 | 1.307 | 57.196 |

All four candidate groups committed twenty **distinct** ROIs and decoded
zero images during the burst. An exploratory candidate with zero pointer
idle delay completed all gestures but invoked Stat forty times and exhibited
higher input lateness, demonstrating why immediate every-ROI calculation
can undermine interaction. The baseline #256 already coalesced this
particular synthetic burst; actual Windows network symptoms are not
claimed reproduced by that benchmark. The previous #260 mid-drag-render
failure was deterministically reproduced by the gated-worker test.

Run `scripts/issue257_resident_benchmark.py --size uhd --repeats 20
--burst-interval-ms 40` and inspect **burst_roi**, not warm_roi.
The owner can use an approved synthetic-fixture directory on a network
drive. No real images or internal measurements are required.

### W05: resident ROI hover, exact uint16 moments and separate presentation

The remaining synthetic repro uses two painted, resident PNGs and repeated
distinct 200×200 Ctrl ROIs followed by ordinary mouse moves. Reducing display
bins alone does not reduce native-code statistics. The existing uint16 path
now reuses immutable integer code/squared-code tables, builds cumulative
counts once per channel, and obtains moments with bounded int64 reductions.
Variance is computed using Python integer intermediates to avoid overflow
and high-DC cancellation; oversized reductions retain the previous histogram
statistics path. Counts, edges, percentile interpolation, native dtype and
measurement semantics are unchanged.

Native multi-image **pointer** ROI results now publish Statistics separately
from the Histogram widget transaction. The single owned zero-interval plot
timer is paused by a new pointer press and revoked by a different committed
request, clear or shutdown. The old values and curves remain visible, but
the appropriate presentation token is revoked until that surface is current.
Legacy Statistics copy/export also refuses pending pointer results. A small
mouse-transparent delayed overlay on each analysis surface shows updating
state without geometry changes; the 80 ms delay applies only to indicator
visibility, never analysis submission. The 24 ms existing pointer-only
coalescing policy is unchanged. Raw row-height recalculation is limited to
topology changes during pointer results; hidden Pivot widgets are not rebuilt
until selected, while the typed Pivot remains current. The chart transaction
still updates all curves together, including a hidden Histogram tab, to
preserve existing plot/export behavior. Initial load, selection, numeric ROI
and YUV delegate rendering retain their existing synchronous presentation
contract. No downstream API or frozen Handoff changes.

Synthetic comparison, exact pre-W05 #260 HEAD (876e134e) against W05,
FHD, 256 display bins, 8 distinct gestures per storage/content range, 70
scheduled 5 ms mouse moves immediately after each release. Both runs used the
same harness; release-to-settled includes the pointer idle window, calculation
and both presentations. Values below are p50/p95 milliseconds.

| Metric | 8-bit baseline | 8-bit W05 | 12-bit content baseline | 12-bit content W05 | 16-bit baseline | 16-bit W05 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Per-image Stat | 2.946/8.947 | 3.749/8.648 | 26.944/44.834 | 8.121/31.013 | 17.494/32.853 | 5.189/10.683 |
| Input deadline lateness | 3.876/47.204 | 2.511/33.815 | 12.112/92.196 | 3.214/33.665 | 6.669/82.019 | 2.065/30.148 |
| Guide callback gap | 12.867/33.007 | 11.839/37.320 | 13.623/66.560 | 12.131/37.019 | 13.315/54.136 | 11.645/30.448 |
| ROI settled | 82.104/156.369 | 83.386/130.205 | 154.804/199.153 | 99.115/140.141 | 123.221/161.934 | 92.959/111.693 |

Every hover group committed all eight distinct ROIs, with no decode during
hover. The guide gaps are delivered scene callback intervals, not paint-to-
display latency; pyqtgraph coalesces moves. The Linux sandbox CPU is variable;
8-bit Stat p50 and guide gap p95 did not improve in this run. 16-bit input
lateness p95 improved but remains above the 16.7 ms aspirational budget.
No production Windows or SMB performance acceptance is inferred.

Windows, from the existing #260 branch (synthetic only):

```powershell
$env:PYTHONPATH = "$PWD\src"
.\.venv\Scripts\python.exe -m pytest -q tests/unit/test_roi.py tests/ui/test_issue257_analysis_scheduler.py tests/ui/test_issue257_resident_interaction.py
.\.venv\Scripts\python.exe scripts/issue257_resident_benchmark.py --size fhd --repeats 8 --hover --include-8bit --bins 256
.\.venv\Scripts\python.exe scripts/issue257_resident_benchmark.py --size fhd --repeats 8 --hover --include-8bit --bins Auto
```

For an approved writable network fixture directory, add `--fixture-parent`
with that directory. Compare hover_roi guide_gap, input_late, Stat and settled
rather than only repeated identical ROI cache hits. Stdout remains a scalar
allowlist; stderr is not safe to share without review. Owner native Windows
GUI and full suite remain mandatory prior to merge.

Local W05 validation: 135 targeted numerical/UI/diagnostic tests passed
(269 warnings in the unpinned Linux Qt environment); a subsequent 51-test
focused run passed (57 warnings), including stale pointer presentation,
overlay delay/input transparency/teardown, legacy export and Pivot
compatibility. Changed-file Ruff lint/format and documentation contract
passed. Scoped mypy with the available unpinned Qt stubs reported the same
17 existing diagnostics before and after W05; pinned CPython 3.10/Qt CI
remains authoritative.

### W06: Statistics render tail and export state publication

Pointer ROI table refreshes formerly recalculated column geometry per cell and
triggered synchronous export readiness checks on each model notification.
The readiness check could also resolve Difference source paths on the GUI
thread, and it was not notified when the pointer result became current.
W06 uses stable, grow-only column widths during pointer presentation, measures
widths once after the cell transaction, and restores the usual resize policy
for non-pointer presentations. Unchanged histogram layout avoids a forced
disable/enable update cycle. The Statistics updating indicator occupies a
fixed rightmost header slot rather than covering the table; Plots keeps its
existing overlay. No new analysis or input delays are introduced.

Explicit presentation state notifications drive export readiness on request
revocation and publication. Statistics Copy/Export becomes available once
the current worker has published Statistics, while Histogram Export waits for
its own current plot transaction. Cell/model notifications for other modes
are coalesced; Difference readiness does not resolve source paths (explicit
export still takes the existing snapshot). The old visible preview is never
exported as the current pointer ROI. Existing numeric semantics, extension
contract and Handoff remain unchanged.

Synthetic FHD, 256 bins, eight distinct two-image Ctrl-drag gestures per
bit depth, 70 scheduled moves immediately after each release, pre-W06
(cf287456) versus W06, same instrumented Linux offscreen harness:

| Metric | 8-bit baseline | 8-bit W06 | 16-bit baseline | 16-bit W06 |
| --- | ---: | ---: | ---: | ---: |
| Statistics render p50/p95 (ms) | 9.191/31.100 | 1.604/3.711 | 17.015/79.315 | 1.682/3.066 |
| Export readiness calls (total) | 235 | 32 | 373 | 32 |
| Input lateness p50/p95 (ms) | 2.610/41.486 | 1.624/18.975 | 3.269/47.794 | 1.861/25.877 |
| Guide callback gap p50/p95 (ms) | 11.183/33.657 | 11.316/24.607 | 11.801/40.511 | 11.111/23.101 |
| ROI settled p50/p95 (ms) | 77.143/127.755 | 54.744/76.970 | 97.202/150.843 | 65.822/83.971 |

All eight distinct gestures committed in each group without decode during
hover. This is a single synthetic comparison on variable sandbox CPU, not a
Windows performance guarantee. The 16-bit maximum guide gap remained
84.697 ms, so the remaining tail is not considered resolved. In this run,
non-hover ROI settled timings did not uniformly improve. Revalidate with
the W05 Windows commands above, focusing on immediate hover after release
and export re-enabling without clicks.

Local focused W06 suite: 60 passed (194 warnings with the available unpinned
Linux Qt environment). Coverage includes actual two-image Ctrl-drag with a
gated worker, header placement, stage-specific export readiness, cache
revisit, Difference readiness without path resolution, and column sizing.
A separate broader run had one plot-controls alignment assertion fail
(1-pixel center mismatch); the exact pre-W06 source reproduces that failure
in the same environment. It was not changed or suppressed. Pinned CI and
native Windows suite/interaction acceptance remain pending.

Owner native Windows interaction follow-up on W06: noticeable improvement
reported. This is qualitative acceptance evidence, not a full-suite PASS or a
claim of zero residual latency. Full pinned Windows pytest and required CI
remain merge gates. Consolidated review scope is PR #260 against main,
including the prerequisite #258 and #259 commits.

### Consolidation and independent review

Two read-only reviewers examined #258, #259 and #260 at their respective
heads. Review reproduced stale legacy Statistics CSV publication when a pointer
ROI was replaced by numerical ROI input: the preview table was populated even
after the current-token authority was revoked. Statistics Copy/Export now
require a matching non-null current and presented token regardless of request
origin. Test fixtures use actual completed analysis rather than manually
populated table rows; numeric ROI and Clear regressions verify exports remain
disabled until current results publish, without an extra click. Independent
re-review found no additional code blocker. Independent focused run: 44 passed
(unpinned Linux, 66 warnings); additional synthetic uint16 parity probe:
57/57 cases (counts/edges and moments/percentiles, including strided inputs).
Local broader focused run after authority fix: 87 passed (218 warnings).

The previously failing hosted checks identified Markdown trailing whitespace and
five pinned-stub typecheck diagnostics; this follow-up removes the whitespace,
casts QTimer receivers before accessing the dynamic signal, and types the
pyqtgraph point return. No CI policy or contract changes. New CI and full
owner Windows validation are required before merge. The shared
`docs/AGENT_HARNESS_NOTES.md` records prevention rules for actual viewport
interaction, stage instrumentation, batching, request authority and safe
diagnostic sharing.

Nonblocking follow-ups: mixed-size initial synchronized fit when the first
ready peer varies, partial-error/explicit ROI during partial peer loading,
and remaining worst-case GUI latency. Do not infer all SMB cases or zero
residual latency from the synthetic run or qualitative owner feedback.


### W07 candidate: mixed-resolution initial fit and partial-load errors

Preserve the existing settled Primary-first synchronized Fit policy. The
initial fit intent is scoped to the visible ordered document IDs/generations
and consumed when the final peer reaches a terminal state, regardless of read
completion order. Ready tiles paint immediately. Explicit mouse/navigation,
zoom, Fit, or Sync changes revoke the provisional automatic fit; subsequent
completion preserves the user's view. With Sync off, newly ready tiles fit
independently. Old replacement previews are not eligible synchronized anchors.

Publish a failed tile immediately without waiting for other foreground reads.
The failed slot retains its ID/generation and interpretation metadata, stops
its spinner, clears any old preview, and labels the failure; terminal worker
cleanup must not overwrite page Error with Ready. Stale tokens cannot change
a newer generation. Reselect/reload uses the canonical existing owner.

Statistics/Histogram and Line use the complete native Current Comparison Page,
not the ready subset. While any selected page source is unresolved, revoke
analysis/export authority and show a waiting or unavailable status without
an analysis spinner. The ready view remains interactive; a provisional ROI
is normalized against every ready reference extent at final publication.
An ROI that does not fit a newly ready smaller source clears rather than
silently exporting different coordinates. Removing/reloading an unavailable
member restores analysis. Explicit Difference pair ownership remains unchanged.

Synthetic regression coverage added to
`tests/ui/test_issue257_progressive_loading.py`: both mixed-shape completion
orders versus the canonical settled Fit, provisional ROI outside a slow
smaller peer, early error while another peer is blocked, export revocation,
deselection/retry, stale error callback, and failed reread of a retained preview.
Existing gated ready-paint/explicit zoom tests remain. Linux executor startup
failed; these Qt tests have not been executed here. Pinned hosted checks and
owner Windows focused/full pytest and native interaction are required. No
Handoff, Enterprise, numerical, or CI-policy changes.

Windows (from repository root on the W07 branch):

```powershell
$env:PYTHONPATH = "$PWD\src"
.\.venv\Scripts\python.exe -m pytest -q tests/ui/test_issue257_progressive_loading.py tests/ui/test_issue257_resident_interaction.py tests/ui/test_issue257_analysis_scheduler.py
.\.venv\Scripts\python.exe -m pytest -q
```

Independent review follow-up: reject scene-level ROI/Line and point reads
from retained pending previews as well as viewport-level input. Exclude stale
preview anchors and choose a current ready Active tile on failure; explicit
ROI Fit revokes provisional fit. A newly ready replacement with Sync Off fits
independently. Revoke empty-page Line worker authority and ignore late errors.
The regression cases also cover both valid and invalid provisional ROI and
scene fallback during a gated failed reread. Initial hosted typecheck and
extension-contract checks passed; formatter findings are addressed separately.
Final-HEAD checks and native Windows tests remain required.

Windows owner regression follow-up: three progressive-loading cases (both
provisional ROI parameters and the early-error case) failed because the generic
MainWindow action refresh could enable Statistics Export based on selection and
column headers, independently of the composed export controller's current-result
token check. Preserve the original assertions and make the composed controller
the sole owner of menu/toolbar readiness and tooltips. Publish incomplete state
even when the producer is already empty. Exercise the generic refresh and verify
menu, toolbar and Copy remain disabled until the complete current result is
published. Focused and full Windows revalidation remain pending.
