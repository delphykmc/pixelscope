# Issue #255 — Core analysis performance (candidate)

Baseline: public main `b8c334a02c6af11b9c5fae0606e8dbcd772c82ed`.
Scope: ordinary encoded image Statistics/Histogram result reuse and exact
uint16 ROI statistics. No extension API, Enterprise model, handoff, source
residency, Qt worker ownership or batch publication policy change.

## Design and invariants

- ComparisonAnalysisPanel owns a Qt-free session LRU of ROI results, limited to
  32 MiB (histogram array payload plus conservative object allowance) and 512
  entries. The cache is cleared on shutdown; no native image, preview, worker
  or document is retained. Decoded-source eviction continues unchanged.
- Only ordinary PNG/BMP/JPEG decodes with an encoded SHA-256 participate.
  The key uses the existing content digest, lexical path, catalog ID,
  generation, dtype, shape, layout, bit depth and analysis parameters.
  The digest is stronger than size/mtime and adds no filesystem call. Explicit
  reopen advances generation; replacement clears the digest. RAW, YUV,
  derived/in-memory inputs and Line Profile keep the existing cache policy.
- Exact uint16 counting covers zero-based integral ranges evenly divisible by
  requested display bins, including full 65536 native codes. Per-channel and
  overall statistics use exact code counts and linear percentiles; display
  counts are grouped separately. Out-of-range data and other dtype/range
  combinations retain the established generic path.
- No speculative source-independent analysis publication: batch completion,
  stale-result fencing and existing debounce remain intact.

## Observed development evidence (Linux, not pinned Windows acceptance)

Python 3.12.16 / NumPy 2.5.5 / OpenCV 5.1.0, normal GC. Same seeded
880x1200 uint16 RGB array, 4096 display bins, 3 warmups and 15 iterations.
Baseline and candidate ran in separate processes. Python tracemalloc peak
includes tracked NumPy allocations, not total process RSS.

| Range | Before p50 / p95 ms | Candidate p50 / p95 ms | Tracked peak before / after bytes |
|---|---:|---:|---:|
| 0–4096 | 9.22 / 11.29 | 8.27 / 9.43 | 10692584 / 10659592 |
| 0–65536 | 246.28 / 286.18 | 17.23 / 31.31 | 50826200 / 12134152 |

Mean/std/percentiles matched in both datasets. A production-composed offscreen
candidate run (7 pairs, 32 MiB forced residency, preload off) performed 14
initial Stat calls; revisit of six pairs performed 12 decodes and **zero**
Stat calls (12 cache hits). The four resident layout switches performed zero
decodes/Stat calls; handler p50 8.22 ms, settled p50 21.33 ms. Settled timing
is not physical display scanout. No physical Windows/SMB performance claim.

An attempted 44-pair/256 MiB candidate run and 7-pair/32 MiB baseline run
both timed out with two selected documents, one ready and one loading, no
foreground workers and no analysis result. This is not attributed to the
cache change; the offscreen runtime uses newer PySide6 than the supported
Windows version. The diagnostic now records bounded incomplete progress and
scalar state on a timeout. Do not treat incomplete runs as successful or
work around them by inflating timeouts. Investigate if reproduced on Windows.

## Windows owner validation

Use pinned repository venv, normal automatic GC and a clean worktree.
The script uses generated fixtures and temporary isolated INI settings; no
existing images are modified. It disables speculative preloading intentionally
to isolate foreground decode and analysis. On a network share, it creates and
removes its own temporary fixture directory; choose a writable test share with
adequate free space. JSON contains scalar phases and no image paths/content.
GUI event-loop settling is measured, not physical first paint/scanout.
Run baseline and candidate separately with identical arguments.

```powershell
git worktree add --detach ..\pixelscope-255-base b8c334a02c6af11b9c5fae0606e8dbcd772c82ed
.\.venv\Scripts\python.exe scripts\issue255_benchmark.py --mode numeric --source-root ..\pixelscope-255-base > baseline-numeric.json
.\.venv\Scripts\python.exe scripts\issue255_benchmark.py --mode numeric > candidate-numeric.json
.\.venv\Scripts\python.exe scripts\issue255_benchmark.py --mode gui --source-root ..\pixelscope-255-base --fixture-parent X:\test > baseline-network.json
.\.venv\Scripts\python.exe scripts\issue255_benchmark.py --mode gui --fixture-parent X:\test > candidate-network.json
```

Replace X:\test with an existing writable directory on the actual network drive.
Omit --fixture-parent for local temporary storage. Defaults: 44 pairs,
256 MiB source budget, 6 revisits, 10 layout switches. For a quick probe use
--pairs 7 --budget-mib 32 --switches 4. Verify complete, evicted count,
revisit Stat calls, decode calls, cache hits and gui_phase_ms (layout/viewer
bind/analysis/line/residency checkpoints). Report incomplete state as-is.
Use focused tests and the owner-local full normal-GC suite before merge.
Optional progressive scheduling is deferred pending Windows measurements.

### Scalar summary and diagnostic event-loop follow-up

Add `--summary` to the same commands to print a fixed allowlist of scalar
fields instead of JSON. For example, after updating the PR branch:

```powershell
.\.venv\Scripts\python.exe scripts\issue255_benchmark.py --mode numeric --summary 2> numeric-local.log
.\.venv\Scripts\python.exe scripts\issue255_benchmark.py --mode gui --summary --pairs 7 --budget-mib 32 --switches 4 2> gui-local.log
.\.venv\Scripts\python.exe scripts\issue255_benchmark.py --mode gui --summary --fixture-parent X:\test 2> gui-network-local.log
```

Only stdout is the allowlisted report; keep stderr logs local (application/Qt
warnings may contain paths). No revision, environment/version, file or image
data, exception text or arbitrary phase name is printed in the summary.
The default JSON mode retains its previous fields and adds max latency,
per-call timings, switch count and structured timeout state. Summary
`decode_sum`/`stat_sum` are sums of worker times per completed selection, not
wall-clock times; `decode_call`/`stat_call` give individual worker-call latency
distributions. A completed selection with no calls has a zero sum and no
per-call samples (NA). Timeout attempt counters are separate from completed
samples. PASS means the stage completed, not numerical parity or performance
acceptance. Check `timeout`, completed counts, cache behavior and numeric
correctness independently; the original exit-status behavior is unchanged.

Synthetic Linux follow-up (normal GC, newer Qt): the previous
processEvents/QTest.qWait polling reproduced a selected source stuck loading
after both decode calls completed, with zero registered and physical foreground
workers, zero stale drops, and zero analysis calls for the timed-out attempt.
The same diagnostic predicate and 30-second deadline were retained, but
waiting now services queued events through a Qt event loop with a 5 ms
timer, without manual processEvents pumping inside the wait. An exploratory
7-pair candidate run completed 7/6/4 stages, with 12 revisit decodes, zero
revisit Stat calls and 12 cache hits. Subsequent revised-harness baseline
7-pair/32 MiB and candidate 44-pair/256 MiB runs both completed. The candidate
evicted all 12 initial sources, had 88 initial decodes/Stat calls, 12 revisit
decodes, zero revisit Stat calls, 12 cache hits, and zero layout decodes/Stat
calls across 10 switches. Baseline had 12 revisit Stat calls. These are
synthetic observations only: the changed waiting method implicates harness
event-loop sensitivity but does not establish why the earlier production
callback was lost, exclude an intermittent Qt lifecycle issue, or establish
Windows/SMB acceptance. No production loader, worker or cache behavior was
changed by this follow-up. Newer Qt disconnect warnings remain visible on
stderr. Re-run both baseline and candidate with the revised harness on
Windows before judging completion or comparing settled latencies.
