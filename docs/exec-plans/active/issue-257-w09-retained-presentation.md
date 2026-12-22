# Issue #257 W09 — retained Histogram/Pivot presentation and attribution

Status: candidate; owner Windows and CI gates pending.
Baseline: `1444cd74a61e2f2bb6141502fa15e1b57202849d`.
Independent of W08: changes only the analysis display, diagnostic and its
tests, not selection or layout routing.

## Scope

For an unchanged plot topology and display settings, exactly equal immutable
native histogram counts and edges (including dtype and shape) retain the
existing projected curves. New current-result tokens still publish even when
values are identical. Changed arrays or topology follow the original
projection, setData and auto-range path. No approximate equality, deferred
export, numeric calculation, histogram definition or bin-count change.

Reuse Pivot cells and header widths when the same source keys/generations,
headers and metric/channel rows remain present. Update exact display and
full-precision tooltip metadata in place. A topology or source generation
change rebuilds normally; invalidation and export token checks are unchanged.
Existing hidden-pointer Pivot policy remains unchanged.

Extend the resident diagnostic with 2/4/6 synthetic images, optional visible
Pivot and explicit scalar statistics transaction, Histogram render and Pivot
render timings. Statistics transaction is inclusive of synchronous child
render phases; do not add these timings. Input deadline and guide callback
metrics are not physical scanout measurements. No fixture paths or source
names enter the allowlisted stdout.

## Validation

`tests/ui/test_issue257_retained_presentation.py` exercises 2/4/6 images
(8/12/16-bit content), distinct pointer ROIs with equal distributions, changed
distributions, current token revocation/publication, exact data, cell/curve
identity, column width/tooltip and clear. Existing scheduler and W07 Pivot
regressions remain unchanged. Benchmark ROI offsets scale with the fitted viewport so UHD/6-image gestures remain
spatially distinct despite integer mouse coordinates. A scalar-only summary
regression covers the new fields and backward-compatible legacy groups.
No Qt/runtime performance claim is made from
static inspection; the executor does not have a complete checkout or Qt
dependencies. Owner Windows full suite and required CI are gates.

Windows commands (repository root):

```powershell
$env:PYTHONPATH = "$PWD\src"
.\.venv\Scripts\python.exe -m pytest -q tests/ui/test_issue257_retained_presentation.py tests/ui/test_issue257_analysis_scheduler.py tests/ui/test_w07_statistics_pivot.py
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe scripts/issue257_resident_benchmark.py --size fhd --images 4 --repeats 8 --hover --include-8bit --pivot
```

Use 2/4/6 and FHD/UHD separately to compare p50/p95/max against a pinned
baseline with the same harness, using disposable synthetic fixtures only.
No arbitrary hosted timing threshold or Handoff/Enterprise change. Refs #257.
