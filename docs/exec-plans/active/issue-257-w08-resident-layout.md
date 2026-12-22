# Issue #257 W08 — settled resident layout-only reuse

Status: candidate; owner Windows and CI gates pending.
Baseline: `1444cd74a61e2f2bb6141502fa15e1b57202849d` (#261 merged).
Owner: ChatGPT-assisted implementation.

## Scope

For a changed Single/Multi/Auto layout with the same complete resident Core
comparison page, retain already-current Statistics and Histogram results and
avoid re-binding the Difference and empty Line surfaces. The canonical viewer
placement, Fit/Sync, Active/Primary, file state, Memo notification, residency,
preload and navigation logic still executes. Existing Line reference-priority
selection is updated if needed without rebuilding the empty plot.

The reuse gate is conservative: ordinary fully ready sources, exact ordered
document instances in all three producers, matching current/presented
Statistics token and ROI scope, no in-flight foreground/analysis/Difference
work, no selected line, no split or bound/visible Difference, no unknown extension
semantics, and a complete selection of 2–6 images on one page. All other
transitions use the existing full binding path, including explicit reload,
pending/error tiles, page changes, active Line, RAW/YUV and split channels.
The synchronous one-shot page identity intent is consumed at the base render
entry; existing composed render wrapper signatures are unchanged and any
unconsumed intent is cleared in finally. No cache key, numerical, public API,
Handoff or Enterprise contract change.

## Regression and owner validation

`tests/ui/test_issue257_resident_layout.py` covers 2/4/6 synthetic images
(8/12/16-bit content), repeated layout transitions, zero redundant binding,
read/stat and GUI source pathname probes, retained result/token and export
readiness, and an explicitly gated reload that must fall back and revoke
export until the new generation is current. It does not impose elapsed-time
thresholds. Run the existing resident interaction and progressive load tests
as well. The executor does not have a complete checkout or Qt dependencies;
local runtime and docs/typecheck checks are not asserted. Hosted checks and
owner Windows validation remain required.

Windows commands (repository root):

```powershell
$env:PYTHONPATH = "$PWD\src"
.\.venv\Scripts\python.exe -m pytest -q tests/ui/test_issue257_resident_layout.py tests/ui/test_issue257_resident_interaction.py tests/ui/test_issue257_progressive_loading.py
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe scripts/issue257_resident_benchmark.py --size fhd --repeats 8 --include-8bit
```

Compare layout handler/settled percentiles on the same machine against the
baseline; use only public synthetic fixtures and share only approved scalar
output. No latency claim without measurements. Refs #257.
