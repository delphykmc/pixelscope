# PixelScope current state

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

### 2026-12-31 PR #318 additional owner architecture review — merge gate reopened

The two successful four-phone recovery smokes are historical evidence, not
closure of the underlying decoder discontinuity. Owner cross-review requested
bounded last-resort indexed gap recovery, independent PTS validation before
append even with Fast Seek disabled, visible recovery counters and attempt
context, GPU budget and fault-injection isolation, Qt snapshot mock repair,
and paused/frontier-boundary recovery smoke. Candidate changes are staged;
Windows native CI, a new immutable DLL pin, independent re-review and owner
Windows validation remain required. The earlier runtime pin is not evidence
for this correction.

### 2026-12-31 Issue #265 V03 cumulative Video Viewer stability checkpoint (PR #318)

PR #318 is the cumulative main-target integration candidate for the linear
review stack #296–#318. The source-tested tip is `4a486335` on
`video/v03d5-local-proof-integration`, based on main `5802730f`.
Preserve the stack's commit and review history with a normal merge commit;
do not individually merge intermediate runtime pins.

Owner Windows D3D11VA four-phone seek/play/pause recovery smoke (12 cycles)
returned `pass=true` on two consecutive attempts at that tested tip.
Independent native and cumulative-stack reviews identified no remaining
code blocker. Five PR workflows passed at the tested tip before retargeting.
Runtime pin remains native `207ec33e`, immutable artifact `d2930e07`,
DLL SHA256 `64d0dfacef3e9b1f1173a92a0d1997b3b9ec2a4648e9d6aa331bec47d7383d67`.
The main-target CI and owner Windows full pytest merge gates are tracked
in #318. This record is not a full-suite PASS or an assertion of merge.
Fast Seek/resume latency, prefix/origin-seal delay and distinct-source 4K30
performance remain separate optimization/qualification work under #265;
the runtime manifest is not GPU-qualified. No Enterprise IQA or Handoff
changes; no change to the previously qualified standalone performance
baseline is claimed.

### 2026-12-30 Issue #265 native Video Viewer (merged) / V03a/V03b and Viewer follow-up candidates

V02g12 and still-image Active ordering fix merged via #295 (`5802730f`),
with Owner Windows full pytest and seven aggregate CI workflows PASS. Runtime
pin remains native source `5efaa066`, artifact `91136cb5` and the exact
verified DLL SHA256 in `src/pixelscope/video/runtime.py`. V03a candidate
keeps the engine frozen and exposes distinct-source tile order and normalized
first-frame alignment; actual pinned SW and Owner tests passed on #296.
V03b native candidate adds an additive signed-frame alignment OPEN with
bounded common overlap; Viewer candidate binds the exact new DLL and exposes
manual OPEN-time offsets and current per-source ordinal. Native SW CI and V03b2 Owner behavior passed. V03b3 host-only candidate
presents the initial frame set, shows actual/indeterminate progress and separates
runtime/open/first-frame timings. The exact V03b2 DLL pin is unchanged.
V03b3 Owner behavior passed. V03b4 reuses the verified runtime across Viewer
recreation in one process with path/inventory/metadata/module checks, not
repeat hashing. V03b4 Owner behavior passed. V03c1 native candidate adds cancellable paused-only
actual contiguous index warmup; immediate unverified jumps still use sequential
decode. Windows native SW build passed and V03c2 binds the independently verified
new artifact; Windows GPU/owner validation remains pending. Prioritize
fast exact random seek and paused alignment changes before HDR multi-stream. Multi-source Full clip,
analysis and runtime installation remain follow-ups.
See the [Viewer integration plan](exec-plans/active/native-video-viewer-integration.md).

### 2026-12-29 Issue #265 native video engine PoC (merged)

Owner-reported progressive startup ~500 ms versus 20–30 s, with expected
playback fields; earlier 4×4K30 zero-drop target met. The standalone native
engine is frozen at the qualified source `aca5e5a8ae947f9b371175759228abdb5af884ed`.
See [freeze and integration plan](exec-plans/active/native-video-engine-freeze.md)
for evidence and explicit limitations. PR #278 merged as `c383138d`; all post-merge
CI passed and owner reported full Windows pytest rerun PASS. Earlier Python
viewer candidates are excluded. No production video UI or package change.
The next [native Viewer integration plan](exec-plans/active/native-video-viewer-integration.md)
starts with a lazy runtime/ABI adapter and preserves still-image behavior.
V02e (#280) merged as `c8e8e325` after owner Windows DLL/full pytest PASS and four CI
workflow successes. V02f candidate adds the opt-in independent File > Open Videos
window, native rendering and asynchronous session/close coordination. Actual Windows
GPU/UI acceptance and owner full pytest are pending; no production distribution change.

### 2026-12-18 Issue #257 interactive performance (candidate)

The [active plan](exec-plans/active/issue-257-interactive-performance.md) tracks
independent ready-tile publication, cache-first ROI scheduling and GUI
responsiveness. The initial synthetic gated-I/O regression reproduces a
foreground batch paint delay and the candidate publishes early ready tiles.
The second candidate slice replaces fixed analysis debounce with event-turn
coalescing and bounded latest-request scheduling, and reuses unchanged
Statistics cells and Histogram curves. Final comparison analysis publication
remains fenced as a batch. The third candidate slice latches Ctrl/Shift drag
intent, avoids repeated active-tile action refresh on cursor movement, moves
Memo source resolution into its attestation worker and notifies Memo of cache
presentation. Actual two-tile viewport tests hold an obsolete Stat worker
while continuing ROI, pan, zoom and pixel interaction; an allowlisted
full-workspace synthetic FHD/UHD benchmark is available. The follow-up
distinguishes continuous distinct Ctrl-drag ROI input from warm-cache
revisits: the viewport owns ROI input independently of scene throttling,
and multi-image pointer releases coalesce across a 24 ms idle window
while newer pointer presses cancel obsolete work. W05 further optimizes
exact uint16 statistics using bounded integer moments and separates the
native multi-image pointer Statistics and Histogram presentation turns;
mouse-transparent updating overlays preserve prior preview values but
fence stale exports. W06 moves the Statistics indicator to its header,
coalesces export readiness notifications, removes source resolution from
readiness checks and stabilizes pointer table column sizing. Synthetic
post-ROI hover probes show lower GUI render and input latency, but tail
delays remain. Owner reports noticeable native Windows interaction
improvement on W06; the full pinned Windows suite, required CI, and remaining
I/O diagnostics are not yet complete.

W07 follow-up candidate makes initial synchronized Fit independent of mixed-size
load order while preserving user navigation, publishes failed tiles immediately,
and fences comparison Statistics/Histogram/Line until the selected native page
is complete. See the active plan for pending regression validation and remaining
worst-case latency work.

### 2026-12-18 Issue #255 Core analysis performance (PR #256)

A bounded, decoded-source-independent ROI result cache for verified ordinary
images and an exact uint16 native-code histogram fast path are implemented.
The [execution record](exec-plans/active/issue-255-core-analysis-performance.md)
contains synthetic Linux evidence and owner Windows validation commands.
Owner reports the numeric/GUI diagnostics and full Windows pytest passed
(one pre-existing intentional duplicate ZIP member warning). Final review
found no code blocker. Actual production SMB acceptance is not inferred.
RAW/YUV, Line Profile, progressive per-source analysis scheduling, public
contract revision and frozen Handoff remain unchanged.

### 2026-12-02 Core/Enterprise operating policy agreement

Issue #253 establishes independent Enterprise ownership and freezes the temporary
IQA Handoff at `854653639d4be2be10bd410ce7f7813bdc644e68`. MAIN maintains generic
Core/host, revision 1 public IQA contracts and a compatibility-only Reference canary.
See [current policy](iqa/IQA_OWNERSHIP.md). No runtime or release version change is
intended; validation evidence belongs to the cleanup PR.

### 2026-11-24 Core v0.2.1 guide and screenshot acceptance

PR #252 corrects the released v0.2.0 User Guide and sets the canonical Core
version to 0.2.1. The owner approved twenty real Windows screenshots captured
at `2d1512690be88fb3fdf7d08865bce8f516179e62`; forty successful child processes
passed the existing repeatability comparison with zero changed fraction.
The manifest and individual coverage decisions now identify those exact bytes.
See the [approval record](exec-plans/active/v0.2.1-screenshot-approval.md) and
[release validation record](exec-plans/active/v0.2.1-user-guide-audit.md).
This is source/documentation acceptance; no new binary qualification or live
Pages deployment is implied. Normal-GC Windows CPython 3.10.11 full validation at
screenshot-promotion source e155e51d passed **2052 tests, 1 warning in 523.36s**;
all four PR workflows also passed. Final main/tag identity is recorded at delivery.

### 2026-11-18 Memo closeout and remaining UNC paths

Memo HTML v10 PR #241 merged as `41ef9ff0` after owner acceptance, independent
source review, 174 combined Memo/Recent/Session tests and three successful final CI
workflows. #240 is closed. Existing baseline RAW height failure remains explicitly
deferred under #236; historical HOLD/full-test records are retained.

Issue #242 follow-up now moves Recent Folder/Session checks and configured-dialog
directory validation off the GUI thread, with bounded preparation, cancellation
and late-result fencing. See the [active plan](exec-plans/active/issue-242-explicit-open.md)
for actual validation and remaining limits. #242 remains open pending review.

### 2026-11-18 disconnected UNC Recent startup correction

PR #243 merged as `f72d1b74` after independent source review and final CI success,
with owner-approved separate disposition of the existing RAW height failure.
Owner next prioritizes Memo PR #241 closeout, then #242 explicit-open/dialog-path
work, before the separate RAW follow-up. Historical HOLD records remain preserved.

Issue #242's startup slice replaces filesystem resolution with lexical Recent-path
normalization and removes Session history callback re-resolution. Stored missing
paths remain listed; source discovery still owns canonical identity. See the
[execution plan](exec-plans/active/issue-242-recent-startup.md) for validation and
limits. Explicit Recent Folder/Session open and dialog-directory checks remain
synchronous follow-up work; this slice does not close all of #242 or change Memo
PR #241's independent merge gate.

> **Memo folder/live-selection candidate (2026-11-12, unmerged):**
> `codex/memo-folder-live-switch-20261112` stores a metadata-only map and root HTML
> with relative `src/` evidence in one guarded folder generation. Old ZIP reading
> is retained. Resident ROI selections avoid reload/registration/viewer rebuilding;
> Memo uses opaque common dock chrome and Ctrl+Shift+M. See
> [the execution record](exec-plans/active/memo-folder-live-switch.md) for validation
> and remaining PR/completion evidence. Earlier #228 format notes are historical.
> Source/test `909f8932` passed **1,955 tests, 1 warning in 468.49s** with normal
> Windows GC. Independent code re-review accepted cleanup-revision and folder-name
> fixes. PR creation is the final delivery step; this branch is not merged.

> **Memo Viewer/report feedback candidate (2026-11-12, unmerged):**
> `codex/memo-viewer-report-20261112` adds passive labeled outlines for all current
> Memo ROIs, a default save filename, a generated sibling HTML/PNG/CSV report folder
> with an Open report link, and crop filename/coordinate footers. Canonical archive
> crops, Session and one-way/reset semantics remain unchanged. Focused regression
> Source/test `785659db` passed **1,936 tests, 1 warning in 450.57s** with normal
> Windows GC. Independent code review found no actionable issue; its pure
> archive/report selection passed 25 tests. Full evidence and actual screenshots
> are in [the feedback plan](exec-plans/active/memo-viewer-report-feedback.md).
> PR #228 tracks final review/merge. This is separate from the completed
> eleven-failure check.

> **Historical eleven-failure verification complete (2026-11-12):** at merged
> `main@97a356f0`, the exact eleven previously failing tests passed in 8.27s and
> the subsequent normal-GC Windows full suite passed **1,918 tests, 1 warning in
> 449.51s**. No production defect reproduced and no source/test changes were made.
> Per the owner's bounded completion rule, this investigation is complete; no
> further root-cause work is pending for those eleven failures. The original cause
> remains unconfirmed. Issue #210 stays open for its broader scope. See
> [the completion record](exec-plans/active/issue-210-review-merge-followup.md#bounded-eleven-failure-verification-complete).

> **ROI Memo review / Windows validation (2026-11-12):** PR #227 source/test
> `5cc63835` passed **1,918 tests, 1 warning in 447.33s**, normal Windows GC.
> Independent review accepted the source after fixing a reproduced external-save
> revision race; the archive regression preserves the newer external bytes.
> Tracked Ruff (402 files), mypy (132 files), docs, strict MkDocs and dependency
> checks passed. The historical eleven UI failures did not reproduce on today's
> 3440x1392 desktop with available native clipboard access; they are not claimed
> repaired by the Memo change. PR #227 / Issue #210 track the merge outcome and
> post-wake investigation. See [the review/follow-up record](exec-plans/active/issue-210-review-merge-followup.md).
> Earlier candidate/Draft statements below are dated historical checkpoints.

> **Memo evidence / preset cleanup candidate (2026-11-09, unmerged):**
> `codex/memo-evidence-cleanup-20261109` consolidates W09b #222 and actual W05/W06
> retirement from #224. Preset engines and hide-only toolbar compatibility are
> removed. Memo captures per-ROI PNGs and optional presented native Statistics,
> saves `.pxmemo` with HTML/PNG/CSV, reopens evidence without originals, and now
> uses one current-context ROI list with immediate memory edits and selection reset.
> Separate Export/Update/source browsing controls are retired; see
> [the current simplification](exec-plans/active/memo-roi-simplification.md). Legacy `.pxreview` stays readable. Earlier W05/W09b records
> below are historical acceptance for their named SHAs, not acceptance of this
> reshaped implementation. See [the active plan](exec-plans/active/memo-evidence-cleanup.md)
> for current scope, evidence and remaining validation. No MAIN merge is claimed.

> **W09b Named Findings — PR #222 Windows integration accepted (2026-11-06):**
> production bootstrap/terminal/teardown wiring is exercised with independent
> save/restart processes and 3 Findings over 2/4/6 RAW/YUV sources. `Side by Side`
> capture and restored Sync button state are fixed. Source/test `1536689f` passed
> **1,951 tests, 1 warning** under normal Windows GC; no implicit Difference
> Calculate during restoration. [Acceptance and environment limits](exec-plans/active/issue-210-w09b-owner-acceptance.md)
> distinguish automated native UI evidence from independent review, which remains
> pending. PR preparation is complete; this does not state W09b is merged into MAIN.

> **W05 comparison presets — PR #218 prepared for merge (2026-11-05):**
> runtime Original 2/4, A/B/Diff and Diff Focus now use canonical MainWindow
> Presented/Active/residency publication and verified per-source physical-view
> continuity with Sync Off. No Session schema or implicit Difference Calculate.
> Code commit `b45a28f4` passed 1,846 normal-GC Windows tests and independent review.
> Validation limits and the W06/W09 handoff are recorded in
> [the W05 completion plan](exec-plans/completed/issue-210-w05-completion.md).
> This is PR preparation evidence; W05 is not yet merged into MAIN.

> **Source cycling convenience validated (2026-10-20):** T rotates the last
> page-local source to Primary in both Single and Multi View. Hold-B Blink is
> retired; Difference/derived tiles are excluded. Windows full validation passed
> 1,567 tests, including replacement of stale Blink runtime coverage; native keyboard
> checks confirmed source cycling and Display Gain preservation. See the
> [validation record](exec-plans/completed/pr194-source-cycle-validation.md), including
> the non-terminating Windows diagnostic and unrelated untracked-lint limitations.

> **Network interaction performance follow-up (2026-10-16, owner accepted):**
> [PR #188](https://github.com/delphykmc/pixelscope/pull/188) addresses the owner's post-#187 interaction
> report. Resident 4K RGB pair selection identified redundant pyqtgraph RGB
> rescaling during GUI paint. The accepted first slice removes it, uses a 256-code uint8
> display-transform lookup, and moves image-surface drop classification into the
> existing registration worker. The owner confirmed improvement and authorized
> merge; Windows full validation passed 1,513 tests. Detailed SMB/Explorer matrix, coordinated gain
> publication and explicit Folder Position Difference intent remain open. See
> [the measurements and validation plan](exec-plans/active/network-interaction-performance.md).

> **Issue #180 performance integration (2026-10-16):** reviewed PRs #182, #183,
> and #184 merged in order, ending at `main@c453789574be6a68d24736a3bd2ed01748168522`.
> Their combined source passed all 1,467 Windows tests under CPython 3.10.11 and
> normal automatic GC. Explicit two-source Quick Compare drops prepare Difference
> in the background with display initially off; Files drag selection commits once
> at release; exact native uint8 histograms use the bounded OpenCV fast path.
> Primary styling #185 and stable Histogram/Analysis presentation #186 also merged,
> ending at `main@f549c24342ce05ed96f7fa9ae3e0597e90324f1a`. #186 records 1,471
> pre-merge tests and 130 post-merge integration tests passing. The completed
> [stack/Primary record](exec-plans/completed/issue-180-performance-followup.md)
> preserves its measurements. PR #187 routes production Open Images/Recent Images
> through queued registration, including worker-side Recent Image network-path
> validation and rejection of late Difference callbacks after shutdown. #180 remains
> open for final real-network/human acceptance evidence in
> [the active plan](exec-plans/active/issue-180-open-images.md).

> **IQA documentation navigation:** Current MAIN/SUB contract and proposed server/storage interface are indexed at [docs/iqa/README.md](iqa/README.md). Older P5/Remote-IQA passages below are historical checkpoints, not live contract requirements.
Snapshot date: 2026-09-10
Current merged `main`: `5f95d6ebbd4bc33079ed3583a03ce02814110e0a`

> **Issue #121 Slice 8 IQA ownership override (2026-10-07):** the historical P5
> Remote-IQA runtime described below is no longer part of normal MAIN production
> ownership. MAIN now supports Core plus the optional company-neutral IQA Reference
> package through `iqa_domain.py`, `iqa_public_contract.py`,
> `iqa_public_fixture.py`, and `pixelscope_iqa_reference/**`. Real provider/model/
> server/storage/auth integration and internal Full packaging are downstream SUB
> responsibilities. See `iqa/IQA_HANDOFF.md` for the current authority. The detailed P5
> sections below are retained as implementation history unless explicitly marked current.

`main` includes the cumulative P5/R history below plus the release-foundation and
local-workflow hardening merged after R closeout:

- P5-A / PR #37 — historical executable schema-v1 compatibility;
- P5-A2 Stage 1 / PR #39 — durable schema-v2 contract;
- P5-A2 Stage 2 / PR #40 — executable schema-v2 reader/domain/math;
- P5-B / PR #38 — IQA Workspace & Local Result Exploration, merged at
  `a44978db783ebcecb0d55f8abb52b583e0fdc47c`;
- PR #41 — repository Ruff-format baseline;
- P5-C / PR #42 — Submission & Shared Storage;
- P5-D / PR #43 — Viewer-linked Scene Inspection, merged at
  `b086443d188eb9daae4bbf4f0faab3ff1d114f93`;
- P5-E / PR #44 — Historical Result Workflow, merged at
  `6a0a334d61a7495b9c3433edfcbd537c8df59468`;
- P5-F / PR #45 — Integration & Performance Hardening, merged at
  `6634447fc3c48545a2482718dd3f444928806218`;
- R0 / PR #46 — state reconciliation and executable refactoring program, merged at
  `a25b3ee1b08dc26b57776fd2a24c3b751f13ebfc`;
- R1 / PR #47 — explicit application/Remote IQA composition seam, merged at
  `808f1e6bccd67e649be71b03798a1a1f407628f8`;
- R2 / PR #48 — explicit worker/resource ownership injection, merged at
  `7c0d326fd2a8ff767ac916d29af1c7d5ee44abd6`;
- R3-A / PR #49 — obsolete pre-P5 Remote scaffold disposition, merged at
  `a97bfb68e1113afea4ea905d7ccbbb1f67a9bde1`.
- R3-B / PR #50 — Session and legacy boundary clarification, merged at
  `6e98baea425f3dfbfacc1140370a77e889673a76`.
- R4-A / PR #51 — common UI test fixtures, merged at
  `336a27e5e10e3d5e8d83bc18046bec837daa5b96`.
- R4-B / PR #52 — smoke-suite decomposition, merged at
  `39b8c77fbf8a497d2787f33b8e119d2ddbed9604`.
- R5 / PR #53 — Windows/offscreen validation hardening, merged at
  `45e718abe28ab600edab41cf04a998029f6fc5f7`.
- R6 / PR #54 — harness and architecture guardrails, merged at
  `7c3dbe386aaff900f0accc7ce460759df80f14e0`.
- R7 / PR #55 — final integration validation and R-program closeout, merged at
  `2f29bf95b8d51c470534cf6decda3033681c75bf`.
- PR #60 — activated the dependency-independent P7 Release Foundation sequence;
- P7-A / PR #61 — PyInstaller 5.7 `onedir` executable foundation;
- P7-B / PR #62 — portable ZIP + Inno Setup distribution;
- P7-C / PR #63 — Owner-local Release Candidate Build & Validation, merged at
  `f3b1437b478e119c425dbf00d627b37f0371889e`;
- WP-A / PR #71 — responsive large-folder registration, merged at
  `a04f70447c5b68be9b5ea694909e4c2b1ecf46c2`;
- WP-B / PR #72 — RAW profile and raw-like binary compatibility, merged at
  `f21416fed49f138a60ca15810a2b23818ced0809`;
- WP-C1 / PR #73 — Native YUV Image Semantics, merged at
  `0b321ea23cb1493664d0187ea9777b94d9b7e81b`;
- Issue #75 / PR #76 — transient reference/sample spatial mapping, merged into the
  WP-C2 integration branch at `2d933ed82ae34ac4ec7fa60b0d6e9133473ce8af`;
- WP-C2 / PR #74 — Native YUV Difference plus the Issue #75 mapping integration,
  merged at `5f95d6ebbd4bc33079ed3583a03ce02814110e0a`.

Issue #77 WP-A is the active ROI-usability candidate on that baseline. It adds exact
X/Y/W/H entry to Statistics and preserves one shared reference-space ROI across a
Current Comparison Page only while every relevant frame fully contains the unchanged
rectangle. A context mismatch clears the ROI; it is never clipped or specialized per
image. Issue #77 remains the planning authority, and WP-B/WP-C are separate PR scopes.

P5 **Remote IQA Platform** through P5-F is retained as historical implementation
evidence. Issue #121 supersedes P5-G/P6 as MAIN production gates: real GPU/IQA
computation, server/storage/auth integration, result publication and internal
qualification are downstream SUB responsibilities and do not block MAIN Core/Reference
completion. R **Repository Refactoring & Validation Hardening** completed through
independently reviewed PR #55 and remains historical completed work.
P7 Release Foundation is now the active repository implementation program: P7-C is
Complete and **P7-D Stage 1 — Release Metadata & Manual Publication Foundation** is
active. P7-D Stage 2 notification-only update discovery/integration is deferred until
the relevant provider/access and, when required, P6 authentication contracts are
authoritative.

Current execution pointer:
[`exec-plans/active/next-phase.md`](exec-plans/active/next-phase.md).

Completed R program record:
[`exec-plans/completed/repository-refactoring-validation-hardening.md`](exec-plans/completed/repository-refactoring-validation-hardening.md).

Durable P5 product/transport contract:
[`iqa/legacy/REMOTE_IQA_CONTRACT.md`](iqa/legacy/REMOTE_IQA_CONTRACT.md).

Current numerical/result contract:
[`iqa/legacy/REMOTE_IQA_V2_SPEC.md`](iqa/legacy/REMOTE_IQA_V2_SPEC.md).

P5-D viewer-linked inspection contract:
[`iqa/legacy/REMOTE_IQA_VIEWER_INSPECTION.md`](iqa/legacy/REMOTE_IQA_VIEWER_INSPECTION.md).

P5-E historical-result contract:
[`iqa/legacy/REMOTE_IQA_HISTORICAL_RESULTS.md`](iqa/legacy/REMOTE_IQA_HISTORICAL_RESULTS.md).

P5-F integration characterization:
[`iqa/legacy/REMOTE_IQA_INTEGRATION_CHARACTERIZATION.md`](iqa/legacy/REMOTE_IQA_INTEGRATION_CHARACTERIZATION.md).

P5-G external validation plan:
[`exec-plans/deferred/p5g-external-gpu-smb-validation.md`](exec-plans/deferred/p5g-external-gpu-smb-validation.md).

Historical schema-v1 compatibility contract:
[`iqa/legacy/REMOTE_IQA_V1_SPEC.md`](iqa/legacy/REMOTE_IQA_V1_SPEC.md).

P7 release-foundation plan:
[`exec-plans/active/p7-release-foundation.md`](exec-plans/active/p7-release-foundation.md).

P7-D Stage 1 publication audit:
[`exec-plans/active/p7-release-publication-audit.md`](exec-plans/active/p7-release-publication-audit.md).

## Authoritative local workspace model

PixelScope retains the P3/P4 ownership hierarchy:

```text
Registered
    ↓ user selection
Selected
    ↓ Selected ordering + page offset / page size 6
Current Comparison Page
    ↓ viewer representation
Presented
    ↓ native-source lifecycle
Resident when required
```

- **Registered** is Files/catalog membership and is not limited to six.
- **Selected** is ordered logical comparison membership and may exceed six.
- **Current Comparison Page** is a derived bounded maximum-six working set.
- **Presented** is current viewer representation.
- **Resident** is decoded native source retained under P2 residency policy only while
  a correctness/runtime owner requires it.

`Analysis Working Set = Current Comparison Page`.

Viewer slots are page-local `1..6`; global Selected ordinal and viewer slot are
separate concepts.

Remote IQA remains a parallel feature-local job/result domain. Submission, Jobs,
historical Results, and passive result browsing do not create a second
Files/Selected/source-residency authority. P5-D may mutate Selected only at the explicit
**Inspect in Viewer** boundary, and then only through the canonical local
registration/selection workflow.

## Current local input policy

Supported local PixelScope image families are:

```text
.png  .bmp  .jpg  .jpeg  .raw  .data  .yuv
```

- `.raw`, `.data`, and `.yuv` remain one **raw-like binary** family. A `.yuv` suffix
  alone does not imply YUV420/YUV422 or any other byte layout.
- WP-C1 adds an explicit native-YUV interpretation for `.yuv`: a JSON with
  `channel_layout=YUV444|YUV422|YUV420`, or the explicit YUV dialog, selects 8-bit
  tightly-packed Y-first + interleaved-UV storage. UV order is fixed; YUV422 requires
  even width and YUV420 requires even width/height.
- Native YUV viewer presentation is fixed BT.601 Full-range RGB, but that RGB preview is
  never numerical authority. Native Y/U/V planes remain authoritative and subsampled
  U/V stay at their native chroma resolution.
- Pixel inspection reports native Y/U/V. Split Channels produces native-resolution
  Y/U/V views presented over the full luma/reference extent. Statistics and Histogram
  use native per-plane sample cardinality. ROI
  maps from luma coordinates to the referenced chroma footprint, and Line Profile keeps
  chroma values at native luma-coordinate sample positions.
- WP-C2's current candidate extends Difference to YUV444↔YUV444, YUV422↔YUV422, and
  YUV420↔YUV420. It exposes exactly Y/U/V with Y as default and subtracts only the
  selected native plane in the 8-bit code domain. Native U/V Difference maps therefore
  retain native chroma resolution. Mixed subsampling and YUV↔non-YUV Difference are
  rejected; Combined/weighted YUV, chroma resampling, converted-range/matrix, and
  cross-bit-depth YUV Difference remain out of scope.
- A non-YUV RAW JSON on `.yuv`, `.imgprops`, or **Generic RAW profile…** keeps the WP-B
  generic RAW/Bayer path. Same-stem precedence remains explicit PixelScope `.json` >
  `.imgprops` > editable interpretation dialog.
- `.imgprops` maps `width`, `height`, `sensorBitWidth`, `imageType=BAYER<n>`, `pattern`,
  and `pedestal`; unknown producer attributes are ignored and packing is not inferred
  from file size.
- Missing `.imgprops` byte-layout metadata defaults to unpacked `uint16`, little-endian,
  LSB alignment where applicable, offset 0, full-scale white, and
  `minimum_row_bytes()` stride.
- New/default RAW dialog stride tracks the current minimum when width, storage format,
  or container changes until the user edits stride. A user-edited stride and explicit
  JSON stride are manual authority and are not silently replaced by later field changes.
- **Open Images...** and direct-file drag/drop are selection-oriented.
- **Open Folder...** and folder drag/drop are registration-oriented.
- Folder registration does not replace Selected or presentation state.
- Registered-but-unselected is valid.
- Issue #77 WP-B adds same-position comparison bootstrap without changing registration:
  a selected image-row submenu chooses another eligible registered folder, while
  Alt+PageUp/Alt+PageDown chooses the nearest eligible previous/next folder. Both append
  the exact natural ordinal through Selected, skip duplicates/short folders, stop at six
  sources, and do not calculate Difference. Plain PageUp/PageDown remains the existing
  atomic Folder Position movement.
- unresolved folder raw-like inputs remain lazy until foreground intent requires
  profile resolution and are excluded from speculative preload. Once either a generic
  RAW profile or native YUV profile is resolved, the source reuses the bounded
  Folder-Position preload/promotion, profile-identity, stale-result, residency, and
  Session v1 persistence lifecycle.
- Session v1 retains its existing profile payload field. Its payload is dispatched
  deterministically by `channel_layout` to `RawProfile` or `YuvProfile`; no Session
  schema-version bump is introduced by WP-C1.

Remote IQA submission remains intentionally narrower:

```text
.png  .bmp  .jpg  .jpeg
```

There is no silent RAW/raw-like conversion for Remote IQA.

## P2/P3/P4 authorities inherited by P5

P5 does not redesign:

- exact native decoded-source residency accounting: established ndarray storage for
  RGB/Gray/Bayer and actual Y + U + V native storage for WP-C1 YUV;
- independent source and Difference memory budgets;
- current-page/correctness source protection;
- off-page Selected/Picked sources remaining evictable;
- Folder Position `+1` max-one speculative preload;
- RUNNING preload foreground promotion;
- application-owned bounded analysis/Display Gain workers;
- numerical source authority for local analysis: `ImageDocument.source` for established
  RGB/Gray/Bayer paths and `NativeYuvFrame` planes for WP-C1 YUV; viewer previews remain
  presentation-only;
- Display Gain as presentation-only state;
- explicit Difference commands: Calculate may reuse or compute the current exact
  Difference identity, while toolbar Diff may reactivate only an already-cached result
  owned by the Current Comparison Page; for native YUV that identity includes document
  generation, subsampling/layout, and selected Y/U/V channel. Passive pair/channel
  selection never leaves another identity presented as current;
- P4-A temporary Pick/Keep curation;
- Session v1 and typed Recent Images/Folders/Sessions.

Remote IQA values are server-authored IQA measurements and must not be presented as
native PixelScope Statistics/Difference output.

## Current IQA result authority — executable schema v2

The governing rule is:

> **Server owns measurement; PixelScope owns reference-dependent comparison,
> reductions, and visualization.**

Schema v2 distinguishes:

- `variant_id` — comparison configuration / IQA Reference slot;
- `source_id` — one concrete source image;
- `scene_id` — evaluation Scene;
- `measurement_context_id` — Scene context that governs the published weighted
  measurement.

A source binding may additionally carry optional `storage_root_id` location metadata.
It is excluded from immutable source identity/equality and from
`measurement_context_id`; old schema-v2 artifacts that omit it remain result-readable.

For every published successful Scene, including successful Scenes inside PARTIAL:

- every declared variant is present exactly once in top-level variant order;
- multiple variant slots may intentionally reference the same concrete `source_id`;
- source dimensions and required physical geometry are compatible/exact as specified;
- PixelScope never aligns, resizes, imputes, or index-zips incompatible grids.

Server measurement authority remains W/S1/S2/count/valid. Canonical Scene absolute
mean is `ΣS1/ΣW`. Dataset absolute summaries expose pooled-weighted and equal-Scene
statistics; the default absolute Overview is `pooled_weighted_mean`.

Reference-dependent comparison is local and uses pair-valid support. The two power
modes remain ratio-of-weighted-means and mean-of-finite-grid-log-ratios. Signed
attributes retain signed target-minus-reference semantics. The default relative
Dataset Overview is the arithmetic mean of valid Scene comparison values.

Schema v1 remains explicit read-only historical compatibility and is never silently
upgraded to v2.

## P5-B canonical result workspace

P5-B / PR #38 owns the local result-browsing path:

- **File > Open IQA Result...** uses canonical version dispatch;
- schema v2 opens summary-first and defaults to Absolute;
- N-way `variant_id` Reference switching is supported;
- Reference-dependent preparation runs off the Qt thread and processes one Scene grid
  at a time while retaining derived scalar results rather than the full grid corpus;
- Absolute/Relative table and Scene Trend presentation reuse canonical v2 math;
- Scene cards expose published source identity/path/hash/location metadata;
- IQA Reference remains independent from local Primary;
- IQA dock float/dock/maximize/reset behavior follows the Plots workspace pattern;
- result browsing itself does not mutate local workspace authority.

P5-D composes explicit native Inspect on top of this workspace; it does not replace the
P5-B reader/controller. P5-E composes historical locator/identity/Provenance around the
same canonical open path.

## P5-C merged client workflow

P5-C / PR #42 is complete and owns Remote IQA Setup/Jobs/shared-storage transport.

### Settings ownership

Application settings schema v6 provides typed machine-local `RemoteIqaSettings`:

```text
server_base_url
storage_roots[] {
    storage_root_id
    client_path
}
staging_root_id
```

`storage_root_id + relative_path` is portable identity. Windows/UNC client paths are
machine-local configuration only. Server physical paths and credentials are not
stored in PixelScope request/result/session artifacts.

### Submission identity

Initial user-facing submission remains exactly two variants `A/B`.

Current Pair is the **A/B pair of underlying Current Comparison Page documents**.
Primary, Active, viewer reorder, Display Gain, Difference, and Split presentation do
not redefine submission identity.

Folder Pair uses immediate eligible non-symlink files, Unicode-NFC deterministic
lexical ordering, equal eligible counts, pair-by-index pairing, equal pair dimensions,
and at most 512 Scenes.

Requests serialize portable source identity/integrity metadata:

```text
storage_root_id
relative_path
sha256
width
height
```

Existing files under a configured root are referenced in place. Outside files may be
content-addressed into the selected staging root using SHA-256, guarded `.part`
publication, containment checks, and atomic final publication/reuse verification.

### Job API

```text
POST /v1/iqa/jobs
GET  /v1/iqa/jobs/{job_id}
GET  /v1/iqa/jobs/{job_id}/result
POST /v1/iqa/jobs/{job_id}/cancel
```

Terminal states are `succeeded`, `partial`, `failed`, and `cancelled`. Only succeeded
and partial terminal jobs resolve published schema-v2 results. Completion never
auto-opens Results. Create is not blindly retried; result-reference recovery is bounded
and idempotent.

### Executable PARTIAL result

P5-C extends schema v2 without a version bump:

- `publication_state = "partial"`;
- ordered `scene_outcomes[]` covers every requested Scene;
- failed/cancelled outcomes carry bounded diagnostics;
- at least one Scene succeeds and at least one fails/cancels;
- `scenes[]` contains only fully published successful Scenes in request order;
- successful Scenes satisfy the same schema-v2 numerical/geometry/cardinality
  invariants as COMPLETE.

P5-B Results explores successful Scenes and reports failed/cancelled Scene outcomes.

### Debug/contract harnesses

Debug-only P5-C tools remain gated by `PIXELSCOPE_REMOTE_IQA_DEBUG`:

- Request Inspector;
- Replay JSON;
- deterministic COMPLETE/PARTIAL result generator;
- real-socket localhost HTTP fault harness.

The localhost server is a client protocol test double, not the GPU server.

## P5-C validation authority

PR #42 merged as `main@24b328d02c0cd56fb79920e069af06d6e4cb706f` only after its
storage/lifecycle blockers were closed, independent latest-head review passed, and the
owner reported final full-repository validation PASS.

That is historical P5-C evidence only. It does not validate P5-F changes.

## P5-D completed implementation state

P5-D adds explicit native Scene inspection to the production composition.

### Source locator, decode, and identity verification

Schema-v2 source bindings may add optional `storage_root_id`.

- no schema bump;
- old v2 without the field still opens through P5-B;
- omission disables native Inspect because PixelScope does not guess roots;
- location metadata is excluded from source equality and `measurement_context_id`;
- root-ID validation is shared with P5-C;
- resolution reuses the P5-C existing-source resolver and containment rules;
- ordinary PNG/BMP/JPG/JPEG dimensions use the exact P5-C bounded-header probe;
- every unique native source is decoded from one encoded byte buffer;
- SHA-256 over that exact buffer must equal the published SHA before commit;
- the resulting decoded `ImageDocument` is carried forward as the verified generation;
- all required variant bindings must pass before local mutation;
- repeated variant bindings to the same `source_id` share one native source identity;
- distinct source identities claiming one physical locator are rejected;
- >6-variant-binding native Inspect is rejected without truncation.

### Canonical local workflow

Successful Inspect:

1. reuses already-Registered paths where present;
2. registers any missing verified unique sources through the ordinary input path;
3. advances canonical load tokens so older foreground/preload decodes stale-drop;
4. publishes each exact already-decoded SHA-bound generation under its canonical
   document ID, accounts/touches it through the normal residency owner, and invalidates
   dependent source-view cache identity when source content changed;
5. only after every verified unique-source generation is present, selects those unique
   sources through the canonical Selected/current-page path so first presentation and
   native analysis observe the verified generation;
6. enforces normal residency eviction after current-page protection exists;
7. leaves normal residency/preload/Difference/analysis ownership unchanged.

Repeated variant bindings that share one native `source_id` still retain every IQA
variant identity. The one canonical Files/native document gets a bounded
**Shared-source spatial binding** selector so overlay and Block Inspector can switch
between the aliased variant fields without duplicating local image identity.

P4-A temporary Picks block initial Inspect. A new Pick made after Inspect is preserved
and invalidates Return rather than being silently cleared by restoration.

### Return lifecycle

The first successful Inspect captures a transient Selected-order / page-anchor /
applicable Active / applicable Primary / layout snapshot. Linked Scene navigation does
not replace this first target.

Return explicitly re-commits the captured page after canonical selection reset. Single
View restores the actual displayed Active source; Multi View restores applicable
Primary and then activates the captured Active tile.

Newer non-IQA Selected/Files/layout/Primary or temporary Pick intent invalidates
Return. Active alone is not an invalidation trigger. The snapshot is not Session v1
persistence.

### Spatial inspection

P5-D reuses the existing schema-v2 Scene grid loader and math:

- Absolute cell value = `S1/W`;
- Relative power = canonical raw target/reference dB;
- Relative signed = raw target-reference delta;
- invalid/pair-invalid cells stay invalid;
- no quality-direction sign flip is applied to the raw spatial field.

Existing affine/grid geometry maps analysis cells to source polygons and source cursor
points back to grid cells. Drawing and hit-testing share non-zero grid origins,
non-integer transforms, valid rectangles, and discarded borders.

Overlay is vector/block based on existing `ImageViewer.view_box`; no full-resolution
heatmap/alpha buffer or secondary viewer/source authority is introduced.

Block Inspector exposes bounded W/S1/S2/count/valid/mean/reference/pair/geometry data.
For a shared native source, the Shared-source spatial binding selector changes the
active aliased `variant_id` used by both overlay painting and Block Inspector while the
canonical Files document remains unchanged.

### Async/stale safety

Verification and grid work use feature-local workers. Generation, result identity,
Scene, local intent, settings revision, and spatial request identity gate publication.
New Result open and shutdown cancel feature-local work and clear overlays.

Remote IQA logical-root mappings are live settings. A mapping change increments the
P5-D locator revision, cancels pending native verification under the older mapping,
and refreshes Inspect availability before any later callback can publish.

## P5-D validation status

P5-D completed its exact-head automated/manual/review gates and merged as PR #43 at
`main@b086443d188eb9daae4bbf4f0faab3ff1d114f93`.
Its focused regression files remain:

```text
tests/unit/test_p5d_scene_inspection.py
tests/unit/test_p5d_source_locator_identity.py
tests/unit/test_p5d_review_closeout_unit.py
tests/ui/test_p5d_viewer_linked_inspection.py
tests/ui/test_p5d_stale_inspection.py
tests/ui/test_p5d_review_closeout.py
tests/ui/test_p5d_alias_spatial_binding.py
```

The complete contract and historical validation matrix remain in
[`iqa/legacy/REMOTE_IQA_VIEWER_INSPECTION.md`](iqa/legacy/REMOTE_IQA_VIEWER_INSPECTION.md). P5-D PASS is not inferred as
P5-F PASS.

## P5-E completed historical workflow

P5-E / PR #44 is merged at
`main@6a0a334d61a7495b9c3433edfcbd537c8df59468`.

It adds the separate max-10 Recent IQA Results history, production logical/local Result
locators, pre-presentation `result_id + schema_version` identity checking, result-only
mode, passive Provenance, live root-remap observation, and stale logical-Recent resolver
protection while preserving P5-B canonical opening, P5-D Inspect, Session v1, and P4-C
Recent ownership.

Its exact durable contract is
[`iqa/legacy/REMOTE_IQA_HISTORICAL_RESULTS.md`](iqa/legacy/REMOTE_IQA_HISTORICAL_RESULTS.md). P5-E validation remains
historical evidence only.

## P5-F completed repository-side hardening state

P5-F follows **measure before optimizing** but is now explicitly scoped to evidence that
can be obtained without the unavailable real GPU/SMB environment.

Repository characterization identified and corrected two ownership/lifetime problems:

- P5-B Result/Reference, P5-D verification/spatial, and P5-E historical resolution are
  isolated onto one application-owned max-two Remote IQA result/file pool. The local
  Statistics/Difference analysis pool remains distinct, and P5-C job operations retain
  their own separate max-two pool.
- production HTTP reuse now uses a lazy proxy. Merely queuing a P5-C operation creates
  no physical `HttpIqaJobClient`; checkout occurs only when the worker performs its first
  HTTP operation. Queued work cleared before execution therefore owns no HTTP resource.

Independent review also tightened the compatibility probe so a non-terminal cancel
response continues polling and a succeeded/partial terminal state remains recorded even
when later Result-reference fetch fails.

Focused regressions cover production pool binding and a four-job/max-two-worker
shutdown case, proving queued work does not create extra physical clients and executing
leases drain after shutdown.

No raw-grid cache, grid preload, adaptive polling, generalized retry, new user Settings,
WebSocket, or optional detail viewer is added without real-environment evidence.

Historical owner validation on implementation head
`f9a81b008d660405fc01e775607d78a91676093e` records focused P5-F, docs, Ruff,
mypy, pip, and diff PASS. Full Windows offscreen pytest records 925 passed, 1 skipped,
and three Qt/pyqtgraph UI failures. Those exact three nodes reproduce identically on
implementation base `main@6a0a334d61a7495b9c3433edfcbd537c8df59468`
under the same environment (`3 failed in 8.72s`), satisfying the independent review's
requested baseline comparison. They are pre-existing/offscreen validation debt rather
than a P5-F regression. No full-suite PASS is claimed. Independent implementation and
architecture review passed, and P5-F merged as PR #45 at
`main@6634447fc3c48545a2482718dd3f444928806218`.

## P5-G external validation state — temporary preflight observed / full qualification deferred

P5-G **External GPU/SMB Validation & Closeout** is the final P5 program gate. The
temporary external server has now provided observed evidence for:

- external connectivity and production create/status transport;
- expected failed terminal stability and cancellation lifecycle;
- failed/cancelled Result non-publication;
- Current Pair Jobs/UI integration;
- mapped-drive/canonical-path shared-root resolution on the client;
- logical root-ID mapping and server-side source verification.

The temporary server then reaches the expected terminal `failed` because IQA computation
is not implemented. This is successful temporary preflight evidence, not a substitute
for real IQA or schema-v2 publication.

The authoritative P5-G execution plan is
[`exec-plans/deferred/p5g-external-gpu-smb-validation.md`](exec-plans/deferred/p5g-external-gpu-smb-validation.md).
Full qualification remains deferred until a real environment can validate IQA/GPU
computation, COMPLETE/PARTIAL schema-v2 publication/result writer, Folder Pair full
end-to-end behavior, historical reopen/remap, native Inspect/spatial flow, complete
shared-root/staging/SMB behavior, coexistence/lifecycle behavior, and real
network/grid/source timing observations.

No full GPU/SMB P5-G PASS has been observed or claimed.

## P7 release-foundation state

P7-0/P7-A/P7-B/P7-C are complete. PR #63 merged P7-C's repository-owned Windows
candidate pipeline and preserved the corporate security boundary around production
publication. P7-D is intentionally split rather than expanded into new phases:

- **P7-D Stage 1 — Release Metadata & Manual Publication Foundation — Active.**
- **P7-D Stage 2 — Notification-only Update Discovery/Integration — Deferred pending
  provider/access authority.**

Stage 1 adds no runtime/network behavior. Stage 2 must obey the durable rule **Update
discovery must never initiate authentication**. Stage 1 does not establish whether the
eventual provider requires application authentication. If it does, only an already-
established approved P6 capability may be used and discovery otherwise skips silently;
if an authoritative provider is usable without application authentication, that path
remains permitted. No common-IdP topology is established by Stage 1.

Historical P5-G external validation and P6 production identity/access integration no
longer gate MAIN. Any real Enterprise IQA validation/authentication sequence is owned by
SUB and may proceed against an exact approved MAIN SHA without adding confidential
contracts back to MAIN.

## Forward sequence

```text
P7-C Owner-local Release Candidate                 COMPLETE — PR #63
    ↓
P7-D Stage 1 Release Metadata & Manual Publication ACTIVE
    ↓
P7-D Stage 2 Notification-only Update Discovery    DEFERRED — provider/access authority pending
    ↓
P7-E Final Release Qualification                   DEFERRED

Enterprise IQA provider/model/server/storage/auth   DOWNSTREAM SUB — separate from MAIN gates
```

### 2026-11-12 Memo feedback candidate (historical pre-merge record)

Exact crop-only PNGs, simpler Memo, ROI-centered navigation and native Windows
locked-HTML repeat-save fix are tracked in
[the feedback plan](exec-plans/active/memo-simple-crops-resave.md).

Additional controls: [explicit Memo recording](exec-plans/active/memo-recording-controls.md)
adds On/Off, list-only Delete, removes redundant Add/Delete buttons and cancels
pending Memo work on Esc while retaining notes. This was the pre-merge state.

Latest PR #229 follow-up: [switch/fit/clean-footer plan](exec-plans/active/memo-switch-fit-clean-footer.md)
tracks accessible recording, bulk deletion, ROI fit, native cache reuse and automatic
HTML opening. This historical candidate preceded the resolved gate recorded below.

### 2026-11-13 Memo final review and validation

Owner accepted the visible workflow and authorized review, merge and six-hour sleep.
PR #229 source/test HEAD `db351ef863ae6da4fd2a9d9139723fd6b361dfa7` passed normal-GC
native Windows full pytest: **1961 passed, 1 intentional ZIP-tamper warning in
467.40s**. Independent read-only source review is **PASS**. All executed CI checks,
tracked-Python Ruff/format and pip check passed. The earlier native gate is resolved;
older failure records remain historical rather than current blockers.
The [merge-readiness closeout](exec-plans/active/memo-switch-fit-clean-footer.md#2026-11-13-merge-readiness-closeout)
records exact commands, reviewed scope and remaining physical DPI/SMB/packaged
execution limits. Only documentation follows that tested source. PR #229 records
the actual merge outcome; Issue #210 receives a comment without changing its
already-closed state. No automatic work continuation is authorized after wake.

### 2026-11-13 screenshot-led sequential UI follow-up

PR #229 merged at `603626d14a479a2a7ad3de74d5b23f57a50abc0c`; Memo implementation
and its independent review/full local gate are complete. Historical #210 is closed;
its latest summary links [#230](https://github.com/delphykmc/pixelscope/issues/230).
The original W00-W13 table is not the current implementation queue. Retired presets,
multiple Memo exports and automatic matching remain retired; format/matching
expansion still requires concrete needs. Current work is
[the sequential readability plan](exec-plans/active/ui-readability-sequential.md).
UI-01 (#231) reflows only the ROI summary at narrow sidebar widths; other visual
candidates require their own capture evidence. No new merge/sleep is authorized.

UI-02 (#233) follows on a separate branch stacked on UI-01 Draft #232. Actual
long/duplicate-name captures found redundant immediate-parent prefixes in analysis
labels despite resolved Files/Viewer aliases. The
[source-label plan](exec-plans/active/ui-source-labels.md) preserves resolved aliases
and standalone basename fallback without changing source/cache authority. Focused
results do not imply new whole-repository validation or merge approval.

### 2026-11-14 recurring native UI failure audit

Owner approved UI-01/UI-02 screenshots but raised the repeated eleven failures as
a merge concern. The [native failure audit](exec-plans/active/native-ui-failure-audit.md)
supersedes any inference that their earlier non-reproduction resolved their cause;
dated historical PASS records remain intact. Merge is held. Clipboard access fails
in a fresh Win32-only process before Qt import. RAW screen-clamp auto-fit and
Difference relayout physical-scale preservation defects are reproduced and being
fixed on a separate branch; focused results are not a whole-repository PASS.

### 2026-11-15 owner-authorized sequential integration

Owner explicitly accepts recording the nine clipboard failures with session lock
as a potential environmental cause and authorizes sequential integration of
#232, #234, #237 and #238 after checking other tests. This supersedes the merge
hold above, not the unresolved cause: clipboard success in an unlocked session
has not been established. No clean full-suite or comprehensive lifecycle claim.
Reviewed source41b49b3f includes narrow ROI summaries, source-label consistency,
RAW screen fit/physical-zoom fixes, compact collision-aware Memo labels and the
canonical toolbar Memo action. See the [audit closeout](exec-plans/active/native-ui-failure-audit.md)
for exact results, exceptions and later test/docs-only successor; PR comments
record actual sequential merge SHAs. Historical failure records are preserved.

### 2026-11-16 unlocked native clipboard verification

At merged main ba0afd00, owner unlocked Windows and requested the failed cases be
rerun. WTS SessionFlags changed from0 (locked) to1 (unlocked); the unchanged
Qt-free native probe now opens the clipboard successfully with both NULL and its
own window handle. The exact nine previously failing clipboard nodes passed
**9 tests in8.68s**. This supplies the missing unlocked-session control and supports
classifying this recurrence as lock-dependent native execution behavior, without
a clipboard product-code fix. Historical failures remain recorded; this focused
PASS does not replace the repository-wide validation record. See the
[audit](exec-plans/active/native-ui-failure-audit.md) for context and limits.

### 2026-11-17 Memo HTML readability candidate

After PR239 merge e6e2265a, actual Chrome review reproduced long report text
overflow (1689px viewport/4760px document). A bounded HTML style change wraps text
and constrains figure width without changing crops, CSV/map data or Save workflow.
Browser2/4/6-source fixtures and960px width are recorded in the
[HTML readability plan](exec-plans/active/memo-html-readability.md). This candidate
is separate from merged work and remains subject to UI review; file-URL automation
was policy-blocked, so browser evidence uses permitted synthetic-only loopbackHTTP.

### Memo HTML cards candidate — PR #241 (2026-11-17, unmerged)

Owner feedback extends the report with prominent ROI cards, metadata badges,
per-crop PNG download and explicit memo copy. Saved Statistics now appear in a
readable table alongside CSV. Historical v3/v2/legacy ZIP readers remain guarded.
See [execution evidence](exec-plans/active/memo-html-readability.md). Owner UI
acceptance and merge remain pending.

PR241 owner follow-up (unmerged): compact crop presentation removes repeated
coordinates/card borders; late Statistics opt-in now targets the selected existing
ROI. Before-fix one/two-image tests reproduced the omission; exact behavior and
validation remain in the Memo HTML execution record.

Owner-requested verification at source57863aba: actual app late-toggle/Save and
Chrome report checks confirmed shared coordinates plus saved Statistics/CSV.
Native normal-GC full pytest: **1999 passed,1 failed,1 warning in647.31s**; the sole
RAW compact-height failure also reproduces unchanged on pre-Memo e6e2265a.
This is not a clean full-suite PASS. See the same execution record for baseline,
independent review, command details and remaining owner acceptance. No merge.

### 2026-11-18 Memo v10 owner acceptance and current gate

Owner checked the later PR241 behavior and authorizes merge only after validation
finds no issue. Latest fetched source7dbc72f2 includes unified Statistics/preview
PSNR, strict all-ROI evidence, saved-HTML reopening and stable new-tab assets.
Independent re-review found cached ROI revisits did not reattach Memo evidence
after bounded-cache eviction. The narrow navigation-flush correction has a failing
before/passing-after regression; **85 focused tests passed in40.11s**. Source897221d5
normal-GC Windows full pytest: **2012 passed,1 failed,1 warning in634.31s**. The sole
failure remains RAW compact-height1078vs955, with RAW source/tests unchanged since
pre-Memo e6e2265a. Independent source review and three CI workflows pass, but the
owner's no-issue merge condition is unmet. PR241 remains Draft/unmerged; the native
0x8001010d diagnostic is retained and no clean whole-repository PASS is claimed.
See [the current execution record](exec-plans/active/memo-html-readability.md).
