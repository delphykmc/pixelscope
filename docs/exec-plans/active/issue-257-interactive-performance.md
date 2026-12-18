# Execution plan: Issue #257 Core interactive performance

Status: Active (publication and analysis slices; not merge-ready)  
Owner: ChatGPT-assisted implementation  
Baseline: `af276ad5060a1b992284d0af656a6edeecf75aa9`  
Last updated: 2026-12-18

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
