# Quality and completion contract

The focused hosted `extension-contract` group protects public IQA job/result
semantics, reusable provider conformance, and static import/ownership guards.
Select it for source/test changes (the guards inspect both trees), reserved SUB
root changes, shared runtime configuration and CI policy changes. It does not launch Qt or replace owner-local
Windows native UI, lifecycle or full-suite acceptance. Run locally with
`python scripts/ci_test_groups.py extension-contract` in the pinned environment.
See [IQA ownership](iqa/IQA_OWNERSHIP.md) for the pre-merge compatibility policy.

A change is complete only when observable behavior is specified, mechanically
checked where practical, and reported with evidence that was actually observed.

## Validation model

PixelScope uses three validation levels. They are complementary, not interchangeable:
a focused PASS proves only the selected contract, while a full-validation PASS is the
only evidence that may be described as a repository-wide clean result.

### 1. Fast development validation

Use this level repeatedly while implementing a change. Keep the loop deterministic and
cheap enough to rerun after each meaningful edit:

- run Ruff lint/format checks while editing source/tests/scripts;
- run the relevant `tests/unit` coverage;
- add the smallest changed-area integration/UI regression needed to reproduce the
  behavior under active development; and
- run `scripts/check_docs.py` when durable documentation or harness references change.

A representative loop is:

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m pytest -q tests\unit
```

Narrower file/module selections are allowed during the inner loop. Fast development
validation is never completion-equivalent and must not be reported as a full-suite
PASS.

### 2. Applicable PR validation

Before review/merge, run the broad cheap repository gates plus every integration/UI/
native slice required by the changed contract. The change-to-check matrix below is the
selection authority; directory responsibility is the primary test-layer signal:

| Directory | Responsibility |
|---|---|
| `tests/unit` | Pure/deterministic logic and contract checks. No production QWidget/event-loop dependency, full-repository copy, MkDocs/offline build, packaging build, or external subprocess requirement. |
| `tests/integration` | Cross-component/repository/system contracts such as repository copies, Git-history behavior, MkDocs/offline-site generation, packaging, or subprocess-backed validation. |
| `tests/ui` | QWidget/QObject composition, Qt events/signals, interaction, teardown, worker/UI ownership, and native-lifecycle regressions. |
| `tests/performance` | Observational performance/resource characterization. Timing may be reported, but elapsed-time thresholds are not correctness gates. |

For applicable PR validation:

- keep Ruff lint/format, mypy, and whitespace/diff checks broad where practical;
- add `pip check` when dependency/runtime packaging state is in scope;
- add documentation/harness checks when docs, workflows, or their source-of-truth
  contracts change;
- select integration/UI/native tests by changed path and contract, not by PR number;
- treat shared/unknown infrastructure changes conservatively: widen validation rather
  than optimistically skipping a potentially affected expensive slice; and
- record the exact commands and observed results in the PR. Do not summarize unrun
  checks as PASS.

Focused CI is supporting evidence, not a substitute for owner/local applicable
validation. CI may use durable change-driven selection to avoid unrelated expensive
jobs, but the PR must still identify which focused suites establish the changed
contract.

### 3. Full validation

Full validation is the repository-wide completion gate. Run it for merge-ready or
milestone checkpoints where repository-wide cleanliness is being claimed, and for
high-risk/shared-infrastructure/native-lifecycle work whose failure can accumulate
outside the focused change area. Run from the repository root with the pinned CPython
3.10 environment:

```powershell
.\.venv\Scripts\python.exe scripts\check_docs.py
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m mypy src
.\.venv\Scripts\python.exe -m pip check
git diff --check
```

The full `pytest -q` run uses normal automatic Python GC. Native Qt/Shiboken lifecycle
canaries remain part of that contract and must not be split, skipped, or masked merely
to reduce accumulated runtime. When Windows/native behavior is part of the risk, the
owner/local Windows result is authoritative.

Pytest prepends this checkout's `src/` through `pyproject.toml` so the tests exercise
the checked-out implementation even when `PYTHONPATH` or an editable installation
points to an older checkout. If a reported missing method exists in source, inspect
the imported module's `__file__` before changing product behavior. This test setting
does not change application launch outside pytest; keep the development editable
installation pointed at the intended checkout (`python -m pip install -e .`).

A bounded low-risk PR may close with applicable PR evidence when the project workflow
explicitly accepts that scope, but it must say that full validation was not run and
must not imply a repository-wide PASS. Conversely, a focused CI PASS never overrides a
known full-validation failure.

Use markers only for truly orthogonal semantics that materially improve durable
selection (for example a native-lifecycle canary). Do not create marker bureaucracy
when the `unit` / `integration` / `ui` / `performance` directory contract is sufficient.

Ruff excludes the repository-local `temp/` diagnostic workspace. Temporary forensic
probes are not production source, tests, or scripts and must not be committed.

If a required command cannot run, record the exact command, failure, reason, and
unverified risk.

Qt UI tests must not leak deferred QObject destruction into later tests.
`tests/ui/conftest.py` drains `QEvent.DeferredDelete` after pytest-qt widget
cleanup because `processEvents()` alone does not guarantee that deferred
deletion is consumed inside local event loops. Keep asynchronous assertions
state/event-driven; do not compensate for cross-test teardown backlog by
inflating `waitUntil()` timeouts or adding fixed sleeps.

### Qt/worker lifecycle contract

Issue #81 establishes the durable ownership boundary for asynchronous Qt work:

- background worker callables must not retain `QObject`/`QWidget` owners merely to
  access computation or helpers; snapshot plain data or a non-UI callable before
  dispatch;
- preallocated Qt widgets/resources require explicit ownership, and GUI-affine
  `QObject` destruction must occur through Qt ownership or affinity-safe deferred
  deletion rather than arbitrary Python-wrapper finalization on a pool thread;
- cancellation is advisory and is not physical worker quiescence. Cancellation or
  owner shutdown revokes result authority immediately, while a physically running
  worker may still finish and queue signals;
- late result/error delivery after final UI disposal must be rejected by the feature
  owner and must not render into released widgets or mutate disposed-owner state;
- application/shared worker-pool quiescence belongs to the actual pool-owner boundary;
  one feature/window must not indiscriminately join or cancel unrelated live work;
- a GUI close path must not synchronously join a worker whose completion or queued
  callbacks require event-loop progress; defer final close until the feature-owned
  pool is physically idle, reject repeated close recursion, and keep late callbacks
  stale after shutdown begins;
- third-party Qt wrapper graphs owned by PixelScope, including pyqtgraph callbacks,
  parentless menus, and plots, require deterministic final disposal when their owner
  is destroyed; ordinary hide/show, floating, or redocking is not a disposal event;
- test-boundary DeferredDelete draining may make teardown deterministic, but must not
  conceal a production ownership defect; and
- `gc.disable()`, blanket `gc.collect()`, arbitrary sleeps, timeout inflation, fatal
  exception suppression, or unconditional global-pool waits are diagnostics or
  masking workarounds, not lifecycle fixes.

Lifecycle hardening should be validated with focused ownership/late-result regression
coverage and repeated Windows full-suite runs under normal automatic Python GC when
native Qt/Shiboken destruction ordering is part of the failure mode.

For P2-F performance characterization, run the observational performance slice
with output enabled before the full repository contract:

```powershell
.\.venv\Scripts\python.exe -m pytest -q -s tests\performance
```

Timing output from this command is characterization evidence only. PASS/FAIL must
come from deterministic correctness, resource, request/lifecycle, and bounded-
ownership assertions rather than an elapsed-time threshold.

## Change-to-check matrix

| Change | Required evidence |
|---|---|
| Numerical/image-processing logic | Unit tests for dtype, promotion, bounds, channel semantics, overflow, non-contiguous arrays, and edge cases |
| Qt state/interaction | Focused UI test plus relevant smoke test; manual Windows check for visual/timing-sensitive behavior |
| Worker/cache/asynchronous lifecycle | Tests for request identity, queued/running distinction, authority transition, stale-result rejection, cancellation/invalidation, generation changes, and bounded resources |
| File/RAW decoding | Valid, malformed, truncated, unsupported, endian, stride, alignment, packing, bit-depth, profile identity, and exact-size policy cases as applicable |
| Persistence/QSettings | Fresh-state, saved-state, invalid/legacy-state, schema migration/future-version behavior, reset scope, and restart behavior |
| External artifact persistence | Schema/kind/version validation, deterministic identity, atomic save, corrupt/future/semantic-invalid rejection before workspace mutation, missing/zero-loadable behavior, round-trip ordering/state, privacy/portability implications, and explicit non-ownership of runtime resources |
| Remote job/storage lifecycle | Portable path identity, request determinism, one-shot create semantics, safe idempotent GET retry, connection/timeout/HTTP/protocol/storage error classification, staging publication/containment/concurrency, shutdown/late-result rejection, and no unintended local source ownership |
| Performance/resource characterization | Representative FHD/UHD and dtype/channel/RAW cases; exact native bytes, cache/residency state, worker ownership, decode count, stale rejection, and output correctness as merge gates; wall-clock timings observational only |
| Application identity/package resources | Focused SVG/PNG/ICO structure and decode tests, application-icon UI test, reproducible-generation check, wheel-content verification, unrelated-CWD launch, and Windows title-bar/Alt+Tab/running-taskbar/DPI visual checks |
| Public workflow/terminology | Product/user documentation update and UI assertions |
| Dependency/packaging | Python 3.10 evidence, `pip check`, packaging-constraint review, and explicit authorization before packaging tools run |
| Documentation/harness | `scripts/check_docs.py`, consistency with current code/PR scope, provenance disclosure when agent-assisted, and diff inspection |
| Numerical/UI architecture boundary | `tests/unit/test_architecture_boundaries.py`; actionable file/line diagnostics for forbidden PySide6 or pyqtgraph imports from `core/` and `io/` |

For application identity changes, run the generator in check mode and verify the
built wheel contains the canonical triplet:

```powershell
.\.venv\Scripts\python.exe scripts\generate_icon_assets.py --check
Remove-Item -Recurse -Force .tmp-wheel -ErrorAction SilentlyContinue
.\.venv\Scripts\python.exe -m pip wheel . --no-deps -w .tmp-wheel
.\.venv\Scripts\python.exe scripts\check_wheel_icon_assets.py .tmp-wheel
```

Source-run title-bar, Alt+Tab, running-taskbar, scaling, and taskbar-background
checks belong to P2-A1. Executable-file, pinned-shortcut, installer-shortcut, and
final packaged-shell identity belong to P7.

## Golden paths

Preserve deterministic fixtures and smoke paths for:

- Standard image and unpacked RAW loading.
- MIPI RAW10/12/14 decoding and packed/unpacked equivalence.
- RAW exact-size policy through `MainWindow` → worker → reader, including
  oversized relaxed/exact behavior and matching JSON-sidecar auto-approval.
- Ordered selection, folder navigation, and fixed one-to-six-image layouts.
- Folder Position planning for one-to-six distinct registered folders, atomic
  endpoint no-op, natural ordering, and predicted PageDown/actual target equality.
- Keyboard separation: Files Up/Down rows, Left/Right selected-image activity,
  and PageUp/PageDown Folder Position membership.
- Folder comparison bootstrap: selected-image context targets, exact natural ordinal,
  additive order, selected/short-folder skipping, six-source capacity, duplicate-name
  disambiguation, non-wrapping Alt+PageUp/Alt+PageDown, subsequent plain Folder Position,
  focus/primary preservation, passive Difference, and direct file/folder D&D regression.
- Shared cursor, zoom, ROI, Histogram, and Line Profile behavior.
- P4-A direct curation: first-Pick baseline capture and stable Pick affordance;
  Active/Primary/Pick separation; depressed Pick plus bright-yellow tile border;
  `1/2/6/7/15/50` Selected cases; cross-page Pick persistence; zero-pick Keep
  Selection disabled; baseline-order Keep Selection; non-picked registration
  retention; Clear Selection and external-Selected-mutation invalidation; derived
  Split/Difference identity rejection; pan/Ctrl+drag ROI/Shift+drag Line behavior
  not toggling Pick; exact Files selection/first-Active state after Keep Selection;
  and Pick/Unpick/Clear causing no source load, generation, residency/protection,
  preload, Difference-cache, or numerical-analysis authority change.
- P4-B Comparison Set persistence: deterministic `.pixelscope` v1 round-trip and
  saved order/Active/applicable Primary/layout; normalized absolute-path identity;
  rejection of blank/relative identities, wrong kind, future schema, invalid layout,
  invalid RawProfile, and corrupt JSON before registration/foreground load; logical
  Selected save semantics independent from temporary Picks; post-Keep curated save;
  atomic replace; partial-missing and zero-loadable behavior; later-page Active →
  derived Current Comparison Page → applicable Primary restore; resolved RAW
  metadata restore versus unresolved lazy RAW; large-set page-bounded foreground
  load/protection; and Save causing no `_ensure_loaded`, residency/protection/LRU,
  preload, Difference/cache, Display Gain, or analysis ownership change.
- P4-C Session v1 and typed Recent: exact Registered/Selected/page-anchor/
  Active/Primary/layout/ROI/Line/Display Gain/Split and eligible-Difference intent;
  legacy Comparison Set v1 read compatibility; complete validation/staging before
  destructive replacement; zero-registered no-mutation; bounded current-page
  foreground reconstruction; explicit Calculate as the only restored Difference
  establishment path; typed max-10 Image/Folder/Session Recent delegation; and no
  persistence ownership of arrays/cache/residency/preload/workers/calculated
  analysis/Picks.
- P4-E focused export: exact current Histogram and Line Profile series serialized in
  deterministic source/channel/sample/bin order; Gray/RGB/Bayer and Full image/ROI
  context preserved; Statistics File-menu/toolbar parity and timestamped defaults;
  Difference metrics CSV plus Statistics/Difference table clipboard CSV; active
  Difference PNG requiring both matching active A/B provenance and a presentation
  key equal to the last settled preview key; stale A/B presentation re-entry staying
  unavailable until the current controls actually settle; filename semantics and PNG
  bytes describing that same presentation; no inactive/cached-only Difference
  promotion or recalculation; configured Export directory reuse; Cancel/write
  failure no workspace mutation; close/recreate safety for queued model callbacks
  and a physically running PNG worker; and no source generation,
  Selected/Active/Primary/Page, residency/preload, or Difference-cache ownership
  change.
- Repeated Single View number-key navigation across an unchanged selected set must
  not restart an identical Statistics/Histogram request, flash **Preparing
  analysis...**, cancel/recreate the same in-flight numerical worker, or rerender
  a completed identical result. ROI, histogram-bin, generation/source-identity,
  channel-layout, or Bayer-pattern changes remain valid recomputation triggers.
- Difference calculation, cache reuse/eviction, metrics, display-only updates,
  and startup cache-budget injection.
- P3-A Difference family/domain semantics: Gray-only channel exposure; RGB/RGBA
  alpha exclusion; same-CFA Bayer; cross-family/size/CFA rejection; native compact
  uint8/uint16 regression; mixed-bit independent full-scale normalization to
  float32 `[0,1]`; `%FS` strict-mask threshold; domain-aware reversed-pair cache
  restore; short validation status plus detailed tooltip; and Settings schema-v5
  native Threshold/Gain live-apply regression.
- P3-A normalized memory behavior: no full-size float64 normalized map, no
  full-size squared-error map, and no full-size float64 percentile copy. P95/P99
  use a fixed 65,536-level normalized histogram and must remain within `1/65535`
  full scale of the corresponding quantile.
- Decoded-source exact-byte accounting, deterministic LRU/protection, soft
  over-budget and oversized-source behavior, eviction invalidation, Files badge
  state, existing-path reload, and stale-result rejection.
- Settings fresh state, round-trip, schema-v4-to-v5, schema-v3 and older migration,
  legacy RAW migration, corrupt-state recovery, future-schema protection, and reset
  separation from workspace persistence.
- General / Files / Performance Settings page navigation, Settings-only RAW
  preference ownership, RAW don't-show partial-update preservation, optional
  default Open/Export locations, last-used-folder fallback, and Difference Map
  Cache/Decoded Source Memory/preload independent and combined restart indication.
- Persisted Difference Threshold/Gain startup injection and live Settings-save
  propagation without restart-required state.
- Split-channel loading placeholders and stale-result rejection.
- Reference/sample spatial mapping: identity regressions; YUV422/420 cell-footprint
  corners and odd ROI coverage; all Bayer CFA phases and invalid lattice sites;
  native split/Difference shapes and memory ownership; full-reference ImageItem extent,
  Fit/100%, cursor, synchronized range, ROI, and Line behavior; mapped-to-identity
  transform reset; exact Difference preview/mapping identity; and Session-v1 Y/U/V
  Difference recipe round-trip/restore without persisted geometry.
- Plots visibility, selected tab, floating/docked/maximized state, and workspace
  restoration.
- Resident-image byte-budget eviction and reload, including more than seven
  resident sources when their bytes fit.
- Exactly-one-position preload, foreground-idle start, separate max-one pool,
  resident reuse, disabled runtime, rapid navigation, plan replacement,
  worker-lifetime-bounded cancellation de-duplication, late-result rejection,
  removal/generation/profile races, RAW exact-size/profile reuse, silent retryable
  failure, and ordinary low-budget residency eviction without a reload loop.
- Running-preload promotion acceptance only after the worker's `started` signal;
  queued/not-started, cancelled, stale, generation/path/profile/exact-policy/token
  mismatch, already-resident, or duplicate-normal-load cases must not promote.
- Promotion once-only ownership: a matching RUNNING next target becomes logical
  foreground authority before old-plan invalidation, leaves speculative
  cancellation ownership, becomes foreground Loading/protected state, and starts
  no second decoder for the same source.
- Promoted success uses normal foreground result application exactly once,
  including exact native `source.nbytes` residency accounting, MRU touch, Files
  residency state, selected-batch render gating, ordinary eviction, and Ready
  status. Deterministic tests assert duplicate decode count rather than elapsed
  time.
- Promoted failure uses normal foreground error/status and P2-D
  `foreground-load/decode` failure diagnostics exactly once; it must not also
  increment speculative preload failure history.
- Rapid navigation away from a promoted decode requests foreground cancellation,
  invalidates token authority, and deterministically rejects a late completion
  even when cancellation cannot stop the decoder.
- Pair/group navigation with preload concurrency one: one exact RUNNING member may
  be promoted while the remaining required members use the normal pool; selected
  batch rendering waits for all required foreground authorities.
- RAW promotion preserves exact registered `RawProfile` identity and exact-size
  policy without speculative dialogs or duplicated RAW decode logic.
- Promotion does not change preload direction/depth/concurrency: still `+1`,
  exactly one Folder Position, max-one preload pool, max-two normal pool, no
  previous/bidirectional/next-next work, and no new Performance setting.
- Frozen deterministic runtime diagnostics over exact source/cache/worker/preload
  values; foreground/preload stale and failure instrumentation; stale cancelled or
  replanned preload failures excluded from recent failure history; bounded failure
  history; Windows/POSIX path, complete credential-assignment, bearer, traceback,
  multiline, and truncation sanitization; and repeated observation without LRU,
  worker, preload, selection, render, or filesystem mutation.
- Promotion diagnostics expose `promotion_count` / **Promoted to foreground: N**.
  A promoted physical preload worker is classified once as logical foreground and
  excluded from speculative preload active counts; diagnostics reads remain
  observation-only.
- **Help > Copy Diagnostics** remains the only diagnostics product surface: old
  Diagnostics dialog absent, clipboard text exactly equals the canonical formatter
  output, a short status-bar confirmation is shown, repeated unchanged copies are
  identical and timestamp-free, registered paths/credentials/traceback/image
  content are excluded, and copying starts/cancels no work or runtime mutation.
- Canonical application-icon loading from package resources independent of CWD.

Add a focused fixture when a bug depends on pixel values, bit depth, Bayer
layout, geometry, memory pressure, or event order. Keep fixtures small unless
resolution or memory behavior is the subject of the test.

## P4-A deterministic curation contract

P4-A acceptance is state/ownership based rather than timing based. Focused Qt-free
state tests and production-composition UI tests must establish direct first-Pick
baseline capture, ID-only baseline/Pick Set lifetime, idempotent Pick/Unpick,
zero-pick safety, original-order Keep Selection, cross-page retention, stable Pick
checked/yellow visual state, and external logical Selected mutation invalidation.
There is no acceptance requirement for an explicit Review Select mode because the
product intentionally has no such mode.

Production UI coverage must also establish the direct presentation-row contract
`Layout | Page | Display Gain | ● Picked N | Clear | Keep`, with complete accessible
command names/tooltips `Clear Selection` and `Keep Selection`, where `● Picked N` is
temporary Pick count; eligible native Multi View tiles expose
`Pick` with stable text; Single View and Split/Difference derived presentations do
not acquire independent Pick identity; pan, Ctrl+drag ROI, and Shift+drag Line
Profile gestures do not toggle Pick; and Keep Selection leaves the Files tree on
exactly the resulting subset with the first result Active.

Workflow-polish coverage must send the actual `S` key event through an active Core
production window, preserve complete Page/range text beyond the compact reservation,
disable page-inapplicable Files Primary actions, and transition Histogram and Line
Profile guidance immediately when their prerequisites become available. Optional
extension action/dock behavior is covered by the public Reference/contribution tests
rather than by a legacy IQA-specific Core shortcut.

Runtime regression must prove that Pick membership itself is inert with respect to
native source ownership. On representative large pending selections, only the
Current Comparison Page may cause ordinary foreground load/protection changes;
Pick/Unpick/Clear Selection must add no `_ensure_loaded()` call, source generation
change, residency byte/protection owner, LRU touch, Comparison Page/Pick preload,
Difference calculation/cache invalidation, or Statistics/Histogram/Line Profile
request churn. Off-page picked sources are allowed to be nonresident and
unprotected.

Derived Split/Difference presentation cannot become an independent Pick identity.
Settings schema remains v5 at the P4-A boundary, the captured baseline/Pick Set is
not persisted, and P4-B persistence is outside P4-A.

Owner/local Windows validation is authoritative for visual affordance, paging,
selection replacement, and cross-feature interaction. Run the focused P4-A suite
before the full repository contract:

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests\unit\test_review_selection.py tests\ui\test_p4a_review_selection.py tests\ui\test_p4a_review_selection_review_fixes.py
```

## P4-B deterministic Comparison Set contract

P4-B acceptance is schema/transaction/ownership based rather than timing based.
The external v1 artifact boundary must establish:

- `.pixelscope` JSON with exact kind/schema version and same-version unknown-field
  tolerance;
- non-empty normalized absolute local source identities, with blank/relative
  persisted paths rejected before normalization;
- deterministic duplicate/member validation and atomic same-directory replacement;
- logical Selected save ordering, temporary Picks ignored until Keep changes logical
  Selected, and Save leaving curation state unchanged;
- complete semantic validation before any source registration or foreground load;
- partial missing-path load and zero-loadable no-mutation behavior;
- saved Active deriving the Current Comparison Page before an applicable page-local
  Primary/layout restore;
- resolved RAW metadata restored before foreground use while unresolved RAW remains
  lazy and Save does not force resolution;
- no persistence ownership of source arrays, source residency/LRU/protection,
  preload/promotion, Difference/cache, Display Gain, analysis requests/results,
  worker/token/generation state, derived documents, transient view state, ROI/Line,
  or P4-A Pick state;
- Settings schema remaining v5 at the P4-B boundary; and
- absolute-path privacy/portability implications documented in product/user docs.

Large pending-set tests must prove Save is metadata-only with respect to load and
residency authority. Large Open tests must prove foreground load/protection remains
bounded to the Active-derived Current Comparison Page rather than all logical
Selected members.

Run the focused P4-B suite before the full repository contract:

```powershell
.\.venv\Scripts\python.exe -m pytest -q `
    tests\unit\test_comparison_set.py `
    tests\ui\test_p4b_comparison_set.py
```

The repository owner reported `36 passed` for this focused command on the current
runtime/test implementation. That report does not imply unobserved docs, Ruff,
format, mypy, pip-check, `git diff --check`, or full-suite PASS after later docs-only
commits.

## P4-C deterministic Session/Recent contract

P4-C acceptance is schema/transaction/reconstruction/observer based. Session v1
must preserve durable workspace intent without serializing runtime ownership.
Focused coverage establishes Registered and exact Selected membership/order,
Current Comparison Page anchor, applicable Active/Primary/layout, ROI/Line, Display
Gain/Split, RAW reconstruction metadata, and eligible current-page Difference recipe;
legacy Comparison Set v1 remains read compatible.

Open must parse once, reject semantically invalid artifacts before destructive
workspace mutation, stage incoming identities before removal, preserve the prior
workspace when zero incoming registrations succeed, foreground-load only the bounded
reconstructed page, and use the inherited source/Display Gain/ROI/Line/Split/
Difference paths. An eligible restored Difference recipe issues one explicit
Calculate and relies on the PR #33 result-ready path to establish active provenance.
Off-page hidden Difference provenance is not persisted.

Typed Recent Image/Folder/Session history is max-10 path-only observer metadata.
Activation delegates to canonical workflows, missing paths use Remove/Keep, and
bookkeeping failure cannot make a successful canonical operation fail. Folder history
must remain unchanged when canonical folder registration finds zero supported images,
including when other folders in the same registration batch succeed. Settings schema
remains v5 at the P4-C boundary and runtime arrays/cache/residency/preload/workers/
calculated analysis/Picks remain non-persistent.

P4-C is merged as PR #31 at
`436033a0d99513fe8db35f08305395127e430af2`; its previously reported owner Windows
validation belongs to that merged implementation and does not imply P4-E PASS.

## P4-E deterministic Analysis Export contract

P4-E acceptance is current-result/serialization/resource based, not timing based.
Export must consume existing canonical/result presentation data and never become an
analysis or source authority.

Focused coverage must establish:

- Statistics File-menu and toolbar Export entry points share the same timestamped
  controller path, suffix/error handling, and successful last-directory behavior
  while preserving Statistics CSV data semantics;
- Histogram CSV uses the exact current rendered series while preserving raw native
  counts/bin edges, current display bin edges/unit mode, deterministic source/
  series/channel ordering, and Full image/Active ROI context for supported Gray,
  RGB, and Bayer behavior;
- Line Profile CSV uses exact current rendered samples with deterministic
  line/source/series/channel/sample order and current X/Y mode semantics;
- Difference metrics CSV preserves source A/B, region, channel, comparison domain,
  effective source bit depths, metric identity, and deterministic numeric values;
  Statistics and Difference metric tables expose full-table CSV clipboard copy with
  headers without changing selected-cell Ctrl+C semantics;
- Difference PNG is unavailable without an explicitly established active result,
  current panel A/B must match active provenance, and the current presentation key
  `(pair/generation/domain/channel/mode/gain/threshold)` must match the last settled
  preview key before export is enabled or a dialog can open;
- `Calculate A/B → uncached C/D → change Mode/Gain/Threshold → return A/B` remains
  non-exportable until the current cached A/B presentation actually settles; after
  settlement the semantic filename and PNG bytes must describe the same preview;
- a cached Difference numerical map is insufficient to make export active and export
  never invokes Calculate merely to satisfy its own availability;
- configured Export directory and last-directory behavior are reused without a new
  Settings schema; default analysis filenames include millisecond-resolution export
  timestamps and user-edited filenames remain respected;
- Cancel/no path and write failure leave the workspace unchanged and provide only
  compact feedback on failure;
- successful export leaves Selected, Active, Primary, Current Comparison Page,
  source generation, Difference cache identity/content, normal source workers,
  preload ownership, and residency semantics unchanged;
- Difference PNG encoding/file I/O uses the existing bounded analysis worker pool
  and introduces no new pool; CSV serialization uses already-computed in-memory
  series;
- production composition installs one stable set of export actions and local table
  controls across repeated composition; teardown disarms late table callbacks; and
- closing/recreating MainWindow while a Difference PNG worker is physically running
  cannot let late completion mutate deleted UI.

Run the focused P4-E suite before the standard repository contract:

```powershell
.\.venv\Scripts\python.exe -m pytest -q `
    tests\unit\test_analysis_export.py `
    tests\unit\test_analysis_export_metrics.py `
    tests\ui\test_p4e_analysis_export.py `
    tests\ui\test_p4e_analysis_productivity.py `
    tests\ui\test_p4e_analysis_export_lifecycle.py `
    tests\ui\test_p4e_analysis_export_review_regressions.py
```

The repository owner reports this requested focused validation and the requested
post-fix static checks PASS on code/test head
`d8fa4b0c0ffe0a3517d37c703c490ec399f8ccf9`. The reported static checks include
`mypy src`, Ruff check, Ruff format check, and `git diff --check`. Any later
merge-closure documentation commit is docs-only and does not extend that observed
runtime/test PASS claim to unrun commands.

Agent-side validation may record only commands actually observed. Owner/local
Windows PySide6 validation remains authoritative when the agent environment does not
contain the pinned Qt runtime.

## P3-A deterministic Difference contract

P3-A acceptance is value/resource based rather than timing based. Focused core,
cache, UI, and integration tests must establish the exact Gray/RGB/Bayer family
rules, effective-bit-depth domain selection, native representation regression,
known normalized full-scale/fractional values, float32 normalized output, bounded
metric allocation form, domain metadata under reversed-pair reuse, and `%FS`
threshold conversion. Representative large-image tests assert values/dtype and
allocation policy without an elapsed-time threshold.

The normalized P95/P99 contract is intentionally deterministic and approximate:
a 65,536-level histogram covers `[0,1]`, so quantile error is bounded by one
histogram step (`1/65535` FS). MAE/MSE/RMSE are accumulated from bounded chunks
and are not histogram-quantized. Native integer percentile semantics remain exact
through the existing integer histogram path.

Owner/local Windows checks cover Gray Difference, mixed-bit normalized Difference,
`%FS` masks, compact validation/tooltips, same-bit native regression, cached and
reversed-pair reuse, and six-source Difference Single View. Packaging tools are
not part of P3-A.

## P2-F deterministic characterization contract

The final P2 automated matrix is representative rather than Cartesian:

| Scenario | Primary contract |
|---|---|
| FHD RGB uint8 | native byte count, RGB histogram counts, preview/difference/mask shape and dtype, zero self-difference |
| FHD grayscale uint16 | native byte count, Gray histogram count, preview, promoted signed dtype, compact absolute dtype, zero self-difference |
| UHD Bayer uint16 profile-described RAW | production RAW/Bayer preview path, Auto 4096-bin RGGB CFA analysis, exact plane counts/content, native bytes, difference metrics, threshold mask |
| Single View repeated Statistics request | identical completed/in-flight request is a no-op; changed ROI/request identity cancels/replaces obsolete work |
| Existing real 4K RGB + RGGB10-u16 RAW fixture | reader/RAW integration and expected image/difference metrics without adding a new large binary fixture |

`tests/performance/test_performance_smoke.py` may print `perf_counter()` timings
for raw-document load/Bayer analysis/difference/metrics/threshold-mask work. No
timing number is a merge gate. The removed historical `threshold_mask < 0.5`
assertion must not be replaced with another arbitrary hardware/load threshold.

P2-wide audit evidence remains distributed through the focused suites rather than
duplicated into one mega-test:

- Settings repository/schema tests cover defaults, current round-trip, v4-to-v5,
  v3/current and older migration, old-valid Difference-cache clamp,
  malformed/invalid state, legacy RAW, future-schema read-only behavior, reset
  scope/workspace preservation, restart semantics, enabled preload, and the
  combined RAM guard at/above its exact boundary.
- Residency/Difference tests cover exact native `source.nbytes`, protected and
  ordinary LRU, low/soft/oversized budgets, reload/no-loop behavior, separate
  Difference budget/accounting, and Difference independence under source pressure.
- Preload/promotion tests cover immediate resident/completed reuse, RUNNING exact
  promotion with one decode, ordinary foreground fallback, exactly-once success
  and failure, pair/group completion, RAW identity/exact-size, logical diagnostics
  classification, no new speculation while a promoted worker owns the max-one
  preload pool, and rapid-navigation stale rejection.
- Diagnostics tests cover exact source/Difference/worker/preload values, promotion
  count, bounded sanitized failures, Copy Diagnostics only, and observation-only
  reads/copies with no LRU, load, preload, cancellation, render, or filesystem
  side effect.
- `tests/ui/test_p2f_analysis_request_dedup.py` covers completed identical-request
  no-op, in-flight worker preservation without cancellation, and changed-request
  cancellation/restart.

Process RSS accounting, live monitoring, telemetry, benchmark UI, preload policy
expansion, new settings/schema, and native optimization are outside P2-F.

## P2-F Windows characterization matrix

Owner/local Windows validation is the authoritative manual closure evidence for
P2-F. Check at minimum:

1. FHD RGB normal navigation.
2. UHD/uint16 navigation.
3. Bayer/RAW navigation.
4. Pair/group PageDown.
5. Already-resident transition.
6. Completed-preload transition.
7. RUNNING-preload promotion.
8. Rapid repeated PageDown.
9. Low source-memory budget.
10. Oversized required source.
11. Difference cache under source pressure.
12. Settings restart semantics.
13. **Help > Copy Diagnostics**.
14. Statistics / Histogram / Line Profile / Difference / Split Channels regression,
    including repeated number-key switching in Single View without Statistics
    preparation churn for an unchanged selected set.

The manual gate is absence of visible stall/regression, incorrect reload,
duplicated-load symptoms, unnecessary identical analysis restart/cancellation,
error/state corruption, or workflow breakage. Any collected timing numbers are
hardware-specific observational evidence only.

The repository has no GitHub Actions workflow. P2-F does not introduce a Windows
CI gate without first observing PySide6/pytest-qt/offscreen reliability and
acceptable suite runtime/resource use on the target runner. Windows CI
introduction is therefore deferred; packaging/installer CI remains P7.

## Historical P5 Remote-IQA quality records

The P5-A through P5-C sections below are retained as pre-retirement validation
history. Their file paths and commands may name modules/tests removed by Issue #121
Slice 8 and **must not be treated as current-HEAD validation instructions**. For the
supported current public IQA boundary and executable validation entry points, use
`docs/iqa/IQA_HANDOFF.md` and the conformance/reference tests named there. Historical
commands are reproducible only from their corresponding repository snapshots.

## P5-A deterministic Remote IQA result contract — historical schema v1

`tests/unit/test_remote_iqa_v1.py` was the deterministic historical schema-v1
compatibility oracle at the P5 snapshot. It verifies the original ten attributes, pairwise math,
W/S1/S2/count/valid recomposition, geometry, and bounded artifact safety. Its exact
historical aggregation behavior is not changed to match v2.

Historical focused command:

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests\unit\test_remote_iqa_v1.py
```

R3-A removed the isolated pre-P5 `/v1/jobs` scaffold and its self-only
`tests/unit/test_remote.py` after history/import/package audit found no supported
consumer. This does not reduce schema-v1 Result compatibility coverage: the canonical
oracle above remains unchanged. Canonical P5-C/P5-F tests covered the `/v1/iqa/jobs` client, localhost/mock
transports, cancellation, and compatibility probe at those historical snapshots.

## P5-A2 executable schema-v2 contract — historical / PR #40

The historical executable-v2 quality baseline was covered by:

```text
tests/unit/test_remote_iqa_v2.py
tests/unit/test_remote_iqa_v2_limits.py
tests/unit/test_remote_iqa_v2_review_regressions.py
```

It establishes canonical v1/v2 dispatch, N-way identity, deterministic measurement
context, Scene/Dataset reductions, both power modes, signed/quality orientation,
pair-valid support, projection checks, exact complete-Scene geometry/cardinality,
summary-first deferred grid access, path/NPZ safety, and explicit bounded ceilings.

P5-C extends this same schema-v2 reader with PARTIAL; it does not create independent
result math.

## P5-B IQA Workspace quality gate — Complete / PR #38

P5-B quality coverage establishes:

- canonical version dispatch and v1 read-only compatibility;
- summary-first Absolute v2 default;
- N-way Reference switching with collision-proof client-local Absolute state;
- stable variant order/labels across Absolute/Relative presentation;
- canonical Dataset/Scene relative reduction;
- one-Scene-at-a-time off-thread Reference preparation with scalar-only retention;
- transactional rollback after deferred-grid failure;
- metadata-only source cards;
- Plots-equivalent dock lifecycle and isolated QSettings tests;
- passive browsing that preserves Files/Selected/Current Comparison Page/Primary/
  Difference/source residency/native analysis/Session state.

P5-B is merged and is now the Results authority consumed by P5-C.

## P5-C Submission & Shared Storage quality gate — Complete / PR #42

P5-C acceptance is contract/transaction/lifecycle/resource based, not timing based.

### Required deterministic coverage

#### Settings and logical storage

- schema-v5→v6 migration preserves prior settings and adds empty/default Remote IQA;
- Remote IQA settings round-trip, corruption/future handling, reset scope, and live
  application behavior where intended;
- portable `storage_root_id` validation and duplicate rejection;
- drive/UNC local mapping validation without serializing physical paths into request/
  result artifacts;
- longest matching configured root;
- path traversal/absolute/cross-platform rejection;
- stream SHA-256 and verified staging reuse;
- staging cross-process/concurrent publication safety;
- symlink/junction resolved containment before any mutation.

#### Request pairing and identity

- Current Pair is exactly the A/B pair of underlying Current Comparison Page
  documents and survives Primary/Active/view-order/presentation changes;
- Folder Pair is immediate/non-recursive/non-symlink, NFC deterministic lexical,
  equal count, pair-by-index, equal dimensions, bounded to 512 Scenes;
- PNG/JPG/JPEG/BMP are eligible and RAW is rejected;
- exact deterministic A-then-B Scene request ordering;
- request JSON contains only logical root/path/SHA/dimensions and no machine-local
  physical paths;
- staging/batch preparation does not mutate Files/Selected/residency/preload.

#### HTTP and Jobs

- exact create/status/result/cancel endpoint paths and response identity validation;
- create POST is sent at most once per submit attempt and is never auto-retried;
- malformed server job IDs are rejected before entering Jobs;
- connect/timeout/HTTP/protocol/storage/configuration errors remain classified and
  bounded;
- polling transitions remain coherent and stale callbacks cannot mutate closed/
  superseded owners;
- terminal succeeded/partial result-reference GET recovers transient failure through
  bounded retry without changing terminal job state or resubmitting;
- retry exhaustion remains visible/actionable;
- failed/cancelled zero-success jobs do not expose Open Result;
- completion never auto-opens Results; explicit Open Result delegates to P5-B.

#### PARTIAL schema v2

- `scene_outcomes[]` covers all requested Scene IDs in order;
- succeeded/failed/cancelled shape and bounded diagnostics;
- one-success + one-failure minimum and all-success/zero-success rejection;
- ordered successful outcome IDs exactly match `scenes[]`;
- successful PARTIAL Scenes use canonical complete-Scene v2 parser/math;
- Dataset summaries include successful Scenes only;
- P5-B partial status/diagnostics render without hiding successful result exploration.

#### Lifetime hardening

- cooperative cancellation checkpoints during preflight/hash/staging and immediately
  before create POST;
- physically running pre-create work cannot create an untracked remote job after
  application shutdown;
- duplicate in-flight submit is blocked;
- timeout after possible create acceptance uses an explicit ambiguous-create policy,
  never blind retry;
- settings change during result-path resolution guarantees newest mapping wins;
- close/recreate and late callbacks cannot mutate deleted UI.

### Focused P5-C validation

Historical P5-C focused command at that snapshot included:

```powershell
.\.venv\Scripts\python.exe -m pytest -q `
    tests\unit\test_p5c_submission.py `
    tests\unit\test_p5c_partial_v2.py `
    tests\unit\test_p5c_request_debug.py `
    tests\unit\test_p5c_debug_replay.py `
    tests\unit\test_p5c_localhost_http.py `
    tests\ui\test_p5c_remote_iqa.py `
    tests\ui\test_p5c_setup_presentation.py `
    tests\ui\test_p5c_debug_replay_ui.py `
    tests\ui\test_p5c_result_retry.py
```

At that historical snapshot, focused staging/shutdown/remap/duplicate-create
regressions were added as those blockers were fixed.

Then run static/docs checks:

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m mypy src
.\.venv\Scripts\python.exe scripts\check_docs.py
git diff --check
```

### Observed P5-C evidence

Observed evidence is recorded without extrapolation:

- `04f8c08...`: historical full P5-C checkpoint — 809 pytest PASS plus Ruff/mypy/
  diff PASS, before later P5-C stages;
- Setup UX + Request Inspector: focused behavior/static PASS through `41384ec...`;
- Replay/fake result stage: focused tests + deterministic COMPLETE generation + Jobs
  replay + explicit P5-B Open Result manual PASS through repaired `444391d...`;
- Stage-4 focused localhost/result-retry/submission/UI command: **26 passed**;
- Stage-4 `mypy src`: **102 source files, no issues**;
- real-socket localhost `normal`: create → polling → terminal result-reference manual
  PASS;
- `result-500-once`: first terminal result-reference GET returned HTTP 500, automatic
  retry returned 200 without resubmission; owner repeated the scenario with a second
  newly-created job and again observed `succeeded`, enabled Open Result, and successful
  result browsing.

Stage-4 formatting findings were mechanically repaired afterward. This list is retained
as historical P5-C evidence and is not a current-head validation claim.

### P5-C final merge gate — historical

After all lifecycle/storage blockers are fixed:

```powershell
.\.venv\Scripts\python.exe scripts\check_docs.py
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m mypy src
.\.venv\Scripts\python.exe -m pip check
git diff --check
```

PR #42 completed its merge process. P5-D/E/F subsequently merged; their focused and
full validation evidence remains in their durable contract/characterization documents.

## R Repository Refactoring & Validation Hardening quality gate — Complete / PR #55

R used focused validation per small slice and reserved full repository validation for
major integration points and final closeout. Behavior, numerical/schema/session/source/
residency, concurrency, retry, and polling contracts remained frozen.

The three Windows offscreen nodes carried from P5-F were explicit validation debt:

- `test_floating_plots_geometry_survives_hide_show_and_restart`;
- `test_single_view_plots_cover_all_selected_images_with_legends_and_tooltips`;
- `test_bayer_statistics_profiles_status_and_channel_split`.

R5 characterization found two test-harness causes: hover tests mapped exact bin-edge or
hidden-plot scene coordinates, and the offscreen platform cannot apply floating-window
geometry even though persisted geometry bytes are loaded correctly. R5 keeps numerical
expectations and same-process geometry checks, uses an interior histogram coordinate,
shows the plot under test, and separates persisted restore authority from unsupported
offscreen window-manager placement. The three nodes passed five consecutive runs, their
related modules passed 19 tests, and the full UI suite passed all 467 tests on the R5
implementation branch. Independent latest-head review passed, and PR #53 merged at
`main@45e718abe28ab600edab41cf04a998029f6fc5f7`; no product source, skip/xfail, or
tolerance changed.

## Completion evidence

Issue #77 WP-A validation covers strict half-open ROI containment, X/Y/W/H Apply and
Enter, drag/editor synchronization, Clear/Esc, Full image scope retention, ordinary
selection and comparison-page transitions, Folder Position, Session restore/skip,
RGB/Gray/Bayer/YUV, mapped Difference reference extents, and split-view reference-space
input. Regression validation must include viewer/Statistics/Histogram/Difference
consumers, native sample cardinality, input/navigation, session, and compact workspace
layout in addition to the repository-wide quality gate below.

R7 final integration validation on `main@7c3dbe386aaff900f0accc7ce460759df80f14e0`
observed the documentation contract pass, `933 passed` with one Windows
directory-symlink privilege skip in 295.96 seconds, Ruff check/format pass, mypy pass
for 117 source files, pip check pass, and diff check pass. Independent review reproduced
the final gates, latest archive-head review passed, and PR #55 merged at
`main@2f29bf95b8d51c470534cf6decda3033681c75bf`. No repository implementation program
is active.

Every agent-assisted change reports:

1. Changed files and purpose.
2. Observable behavior added, changed, or intentionally preserved.
3. Explicit in-scope and out-of-scope items.
4. Commands run and exact pass/fail results.
5. Manual checks and environment.
6. Known limitations, deferred work, and unverified areas.
7. Product, architecture, decision, roadmap, current-state, or execution-plan
   updates.
8. Removal or retention rationale for temporary scripts and compatibility paths.
9. Actual agent provenance: observed author/committer, co-author fallback if
   used, account used for GitHub comments/reviews, and confirmation that existing
   human commits were not rewritten.

Do not claim a check passed unless its output was observed. Generated code
volume and commit count are not quality signals.
