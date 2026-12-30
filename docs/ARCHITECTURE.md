# Architecture

## Current boundaries and data flow

The opt-in native Video Viewer is a MainWindow-owned independent top-level window.
Its runtime verification runs in a dedicated plain worker with no Qt objects; its
native Session and borrowed child HWND are owned by the GUI thread and preserved
through cooperative shutdown, completion drain and destroy. The Viewer polls metadata
only; native DXGI renders, and the still-image registry/analysis is not involved.
MainWindow honors existing close confirmation and worker filters before deferring
final close until the Video Viewer drains. See the [integration plan](exec-plans/active/native-video-viewer-integration.md)
for scope and owner acceptance; no release packaging is implied.

Explicit Session and file-dialog path preparation uses a window-owned
`PathPreparationController`: one physically running worker, at most one latest
pending request, weak GUI continuations and deterministic close deferral. Worker
functions in `io/session_preparation.py` and `io/dialog_directory.py` receive only
plain data/repository objects. A definition-time `prepared_dialog` command decorator
reuses this owner without runtime instance-method replacement. Session GUI commit
uses registration's `register_prepared_input` metadata context; registration discovery
itself also receives a standalone callable instead of a bound controller method.
No filesystem canonicalization is repeated during prepared Session registration.

`io` discovers and decodes files into source arrays. `core.ImageDocument` owns
native source arrays, metadata, canonical preview data, generation state, and
source-local caches. `core` performs Bayer handling, display conversion,
statistics/histogram, line-profile, and Difference math without Qt. `workers` runs
expensive I/O and numerics in bounded `QThreadPool` workers. `ui` renders derived
presentation and emits lightweight interaction state. `app.MainWindow` owns the
registered document catalog, ordered selection, Current Comparison Page derivation,
presentation orchestration, settings composition, load identity, source residency
integration, and window lifecycle.

`core/` and `io/` must not import PySide6 or pyqtgraph. The repository enforces this
stable numerical/presentation boundary in `tests/unit/test_architecture_boundaries.py`.

Native `ImageDocument.source` remains authoritative for analysis. Viewer preview
is derived presentation and must not redefine source, Difference, Statistics,
Histogram, Line Profile, Split Channel, or residency domains.

`core.spatial_sampling.SpatialSampling` separates native sample geometry from the
reference geometry used for viewer interaction. The immutable, Qt-free metadata is
transient `ImageDocument` semantics: `shape`, source/preview arrays, Difference maps,
metrics, cache bytes, and exports stay native-sized, while `reference_shape` governs
Fit/100%, cursor, zoom/pan, ROI, and Line overlays. `ImageDocument.pixel_at()` remains
native-local; `sample_lookup_at_reference()` is the explicit mapped inspection path.
Direct images use identity mapping, YUV chroma uses cell-footprint mapping, and Bayer
channels use phase-aware point-lattice mapping.

`MainWindow._shared_roi` is the sole active ROI authority. Viewer drag and Statistics
numeric entry publish immutable `RoiBounds`; `core.roi.roi_fits_shape()` validates the
unchanged half-open rectangle against each relevant `ImageDocument.reference_shape`.
Reconciliation occurs before viewer and analysis binding. An invalid new proposal is
rejected, while an existing ROI that becomes invalid after a Current Comparison Page
context change is cleared everywhere. Neither path clips to a common native shape or
creates presentation-local numerical authority. The Statistics editor mirrors active
ROI state separately from its Full image/Active ROI analysis-request bounds.

## P3-D input and comparison ownership model

P3-D separates five runtime layers:

```text
Registered
    ↓ user selection
Selected
    ↓ Selected ordering + page offset / size 6
Current Comparison Page
    ↓ viewer representation
Presented
    ↓ native-source lifecycle
Resident when required
```

- **Registered** is catalog membership in `MainWindow.documents` / Files tree.
- **Selected** is the ordered logical comparison set represented by Files selection
  plus `_selection_order`; it may exceed six images.
- **Current Comparison Page** is a derived bounded view of Selected, calculated from
  Selected ordering and `_page_start` with `COMPARISON_PAGE_SIZE = 6`. It is not a
  separately owned document collection.
- **Presented** is the viewer representation of that page. Multi View presents the
  current page; Single View presents one active image while retaining page context.
- **Resident** is native decoded source retained by `ResidencyManager` only while
  required by current correctness/runtime owners.

`MainWindow.current_comparison_documents()` is the semantic authority for the
bounded comparison working set. The following consume the same page:

- Multi View binding and Single View page context;
- Statistics and Histogram;
- Line Profile;
- selection-derived Difference inputs;
- ROI/Line normalization;
- foreground page-load completion;
- current-page source-residency protection;
- local viewer slot mapping.

Feature-owned explicit Difference pair/reference authority remains separate.

W05 comparison-plan overlays, their ephemeral view-state owner and W06 workspace
preset owners are retired. Canonical `_render_selection`, source selection/page,
the existing Difference panel and Single/Multi View remain presentation authorities.
Native dock/splitter persistence and reset remain; obsolete per-preset settings are
removed without altering the native layout cache. W04 durable viewport restoration
continues to serve Memo, without a second comparison planner or workspace mode.

Memo reuses the W09a `ReviewDocumentV1` and existing source verification/restore
pipeline. `io/memo_archive.py` wraps that record in a bounded `.pxmemo` ZIP with
immutable per-finding/source PNGs and optional native ROI Statistics CSVs. Legacy
`.pxreview` imports remain metadata-only until the user creates new inspection
points; old images are never retrospectively fabricated. The current ROI-list interaction contract is in
[the simplification plan](exec-plans/active/memo-roi-simplification.md). Stable
MainWindow manual-ROI and source-publication signals drive ROI creation/context
reset; no file discovery or reverse note matching is installed. Save embeds static
HTML alongside PNG/CSV evidence; the coordinator has no separate Export flow.
Crop encoding, archive
validation, thumbnails and HTML export run in bounded workers. Only small thumbnail
PNGs reach the GUI. The capture fence rejects source/ROI/view revisions; W02 result
revisions matter only when Statistics were explicitly requested. Text edits preserve
pixels, and source absence never removes historical crops or notes. Save/export
consume frozen evidence rather than current viewer pixels. Source verification
still gates live restoration; historical CSVs never publish current analysis.
Memo close waits for file operations; unwritten notes are temporary and do not
request a separate discard confirmation. No Base import or forced layout of IQA contributions is introduced.

`Analysis Working Set = Current Comparison Page`.
Viewer slots are always `1..6` within the Current Comparison Page. A global Selected
ordinal is never used as a viewer slot.

The six-image Current Comparison Page is a working-set boundary, not a registration
or logical-selection limit. Registration and Selected may contain arbitrary
practical image counts.

### Discovery contract

`io.path_discovery` owns the supported family and picker contract:

```text
.png  .bmp  .jpg  .jpeg  .raw
Supported Images (*.png *.bmp *.jpg *.jpeg *.raw)
```

Unsupported extensions are ignored and never interpreted as RAW. A `.json`
sidecar is attached only to an exact same-basename `.raw` `ImageInput`; JSON never
becomes a standalone image document.

`MainWindow._register_input()` creates or reuses catalog documents.
`_register_inputs()` remains registration-only; callers own subsequent selection
and presentation. Folder discovery is catalog/lazy registration and must not force
resident sources to reread merely because a folder was rediscovered.

An explicit direct-file reopen has a different contract. Reopening the same canonical
path preserves the existing document id but creates a new source generation and
invalidates residency/derived presentation. If that document remains selected,
`MainWindow._refresh_reopened_selected_documents()` is the single bridge that starts
the foreground reread. Production filesystem D&D surfaces must go through
`RegistrationController` for discovery/registration/progress. Presentation-specific
controllers such as Quick Compare consume registration completion; they must not
create a parallel registration path.

This separation keeps catalog identity, source lifetime, and presentation ownership
distinct while making Files-tree, Main/empty-surface, and Image-view D&D obey the same
same-path refresh semantics. The obsolete exactly-two-folder `pair_folders()`
abstraction is not part of the P3-D input architecture.

### Selection-oriented image input

`Open Images...` remains an explicit replacement workflow:

```text
discover inputs
    ↓
register every supported direct file
    ↓
replace current Selected with the ordered direct-file set
    ↓
derive Current Comparison Page from image 1
```

Production Open Images and Recent Images share `MainWindow.open_image_paths` and
the existing serialized `RegistrationController` queue. Their requests explicitly
replace Selected after discovery/registration, preserve existing natural order and
deduplication, and never trigger the Drop-specific passive Difference scheduler.
Only explicit file inputs are accepted; filesystem filtering/discovery runs on the
registration worker, while RAW/YUV profile confirmation remains GUI-affine. Recent
history uses the same staged, post-first-paint persistence as direct Drop.
Recent Images also performs its typed `stat` preflight on that worker, before
discovery. Missing/wrong-kind results return to the GUI for Remove/Keep or warning
without changing the workspace; the same generation/cancellation/shutdown guards
reject late feedback. Modal feedback retains queue ownership until it returns.
This does not make Recent Folder registration or Session restore asynchronous,
and cancellation cannot interrupt an operating-system network filesystem call.
Window close also clears the Quick Compare passive Difference retry timer.
DifferencePanel shutdown revokes late map/error publication before child widgets
are destroyed; queued results cannot populate caches or read deleted controls.
Standalone MainWindow's synchronous registration API remains available to its
minimal composition; production input does not introduce a second pool or owner.

Direct image-file D&D is context-sensitive without creating another selection
authority. When Selected is empty, the dropped batch establishes the initial
Selected set and starts on its first Comparison Page. When Selected already contains
images, newly dropped direct files are appended in drop order and the Comparison Page
containing the final newly added source is revealed. A same-path file that is already
Selected is not duplicated or reordered; it is treated as an explicit source refresh
and advances that document's generation.

Image View Quick Compare follows the same registration and same-path refresh contract
through `RegistrationController`. Eligible explicit two-source drops in Files or
Image View schedule passive Difference map/metric caching after yielding to Qt;
sources remain visible and Difference display stays off until requested. Ordinary
Files selection does not schedule Difference. A first batch starts on Page 1; later additive
batches reveal their final newly added source. Quick Compare may choose presentation
after registration completes, but it does not own filesystem registration.

Primary reordering retains source-to-viewer association. ImageViewer skips native
Active styling/cursor updates when both its state and stylesheet already match;
ReviewSelectionController reapplies tile styles only when Active styling or the
dynamic `reviewPicked` property changes. Actual Pick transitions still force Qt
repolishing even when the stylesheet text is unchanged. Initialization and real
Active transitions preserve cursor opacity and borders. These checks retain the
existing Qt ownership graph and introduce no runtime method replacement.

More than six supplied images remain registered and Selected. Initial population
starts with images 1–6; later additive D&D may move the Current Comparison Page
without changing Selected membership/order.

### Registration-oriented folder input

`Open Folder...` uses the native single-directory
`QFileDialog.getExistingDirectory()` path and registers one folder per invocation.
Multiple-folder registration remains supported through folder drag/drop and the
registration API, with deterministic resolved-path deduplication where multiple
paths are supplied. No custom multi-directory picker or Windows COM dependency is
introduced.

Opened or dropped folders use:

```text
discover supported immediate contents
    ↓
register catalog documents
    ↓
no Selected change
    ↓
no Current Comparison Page change
    ↓
no presentation change
```

There is no six-folder limit and no exactly-two-folder comparison special case.
Folder registration does not call `_select_document_ids()` or `_render_selection()`.
Therefore current layout, active/primary state, ROI, Line Profile, Difference state,
Display Gain, zoom/pan preservation state, resident ownership, and Difference
cache remain untouched by the registration operation itself.

Mixed file + folder drop keeps both intents: folders register first without
selection mutation; explicit dropped files then follow the direct-file selection
semantics above. Folder contents are never implicitly added to that explicit
selection.

Folders with no supported images are skipped independently. Registration status
reports registered image/folder counts without implying presentation.

### Registered but unselected workspace

`documents > 0` with zero selected documents is a valid state. `EmptyWorkspace`
uses the same central-stack component in two modes:

- truly empty: **Drop images or folders here**, with Open Images/Open Folder;
- registered but unselected: **Select an image from Files to view**.

Actions that require a Selected/current-page source remain unavailable until
selection creates an applicable comparison lifecycle.

## Current Comparison Page navigation

The page size is conceptually fixed at six even when Single View presents only one
image. `_view_capacity` is therefore not the logical page-size authority.

For `Selected <= 6`, Current Comparison Page equals Selected and existing
Auto/Single/Multi semantics remain unchanged.

For `Selected > 6`:

- `_page_start` is aligned in six-image increments and page membership is derived
  from Selected ordering;
- an exact one-source additive Files selection reveals the Comparison Page containing
  that newly added source when it would otherwise remain off-page;
- direct-file D&D distinguishes initial population from extension: empty Selected
  starts on Page 1, while non-empty Selected appends only new dropped sources and
  reveals the page containing the final addition;
- explicit additive workflows may request the same reveal through
  `_select_document_ids(..., reveal_document_id=...)`. Quick Compare uses no reveal
  for its initial batch and reveals the final addition only when extending an
  existing Selected set. The same-position folder bootstrap reveals its added source;
- Open Images, Session/Comparison Set reconstruction, Keep Selection, bulk Files
  selection, and same-count folder navigation retain their existing page rules;
- Previous/Next Comparison Page are separate coarse actions using
  `Ctrl+Left` / `Ctrl+Right` with non-wrapping endpoints; their application-wide
  `QShortcut` is enabled only while movement in that direction is available, so unavailable
  Ctrl+Arrow input remains owned by the focused control;
- the presentation-control row above the image workspace keeps Page status and the
  current Selected range visible even for a single page; previous/next arrows remain
  present and disable at unavailable endpoints;
- `Left` / `Right` remain Previous/Next Selected Image fine navigation across the
  complete ordered Selected set;
- fine navigation crossing a page boundary updates `_page_start` so the active
  image remains inside Current Comparison Page;
- number keys `1..6` use the current page-local slot in Single View;
- page movement preserves the active local slot when possible and clamps it on a
  short final page;
- primary/focus reordering is applied only to documents already in the Current
  Comparison Page and does not change Selected ordering or page membership;
- large-selection Multi View uses six-slot `Grid 3x2` geometry even on a partial
  final page; unused slots are cleared rather than reflowing to 3/4/5-image
  geometry.

`MultiCompareView.set_documents()` accepts a fixed geometry count and local-slot
presentation mode for this bounded large-selection case. For `Selected <= 6`, the
existing fixed two/three/four/five/six geometry contract is retained.

### Split Channels presentation working set

Split Channels does not add Registered or Selected documents. When exactly one
supported RGB/RGBA, Bayer, or native YUV source is Selected, PixelScope derives a
transient presentation working set (`R/G/B`, `R/Gr/Gb/B`, or `Y/U/V`). Multi View presents those
subchannels with an explicit Primary; Single View presents one subchannel and uses
local number/header/Left/Right navigation across the same transient set. Primary
and active subchannel state survive Single/Multi presentation changes. Files still
contains and selects only the original source, while Statistics, Histogram, Line
Profile, Difference authority, source loading, and residency remain bound to the
native Current Comparison Page source. Pending/loading sources keep channel
placeholders so an unsplit stale frame is never presented while Split is active.
Native YUV and Bayer split arrays are not expanded for display. Their spatial mapping
places the existing native preview over the source reference extent. YUV U/V samples
represent 2×1 or 2×2 footprints; Bayer samples remain CFA lattice points with the
authoritative row/column phase even when a dense macrocell is painted for usability.

## P4-A temporary curation boundary

P4-A adds curation state without inserting a new source/analysis ownership layer.
The product flow is:

```text
Registered
    ↓
Selected
    ↓
Current Comparison Page
    ↓
direct temporary Pick Set
    ↓ Keep Selection
new Selected subset
```

`core.review_selection.ReviewSelectionState` is a Qt-free workflow model containing
only:

- `baseline_selected_ids`: ordered source-document IDs captured on the first direct
  checked Pick for the current logical Selected set;
- `picked_ids`: an unordered membership set of native source-document IDs;
- `active`: internal captured-baseline state, not a user-facing mode.

It does not hold `ImageDocument` objects, native/preview arrays, resident/cache
objects, workers, RAW profile copies, Current Comparison Page copies, or derived
Split/Difference documents. `kept_selected_ids()` filters baseline order by picked
membership so application order never depends on pick order.

`ui.review_selection.ReviewSelectionController` owns direct temporary-curation
orchestration. Production composition adds the compact visible labels
`● Picked N / Clear / Keep` after Display Gain in the presentation row; the latter
two retain the complete accessible command names and tooltips `Clear Selection` /
`Keep Selection`. There is no Review Select entry control and no user-facing Cancel
action. `● Picked N` is the temporary Pick Set count rather than Files logical
Selected count.

`TileHeader` owns the explicit stable **Pick** affordance on eligible native-source
Multi View tiles and emits ID-free UI intent. The first checked Pick captures the
baseline; checked membership keeps the text `Pick`, uses the depressed button state,
and sets the viewer `reviewPicked` property so `tile_style()` applies a bright-yellow
tile-wide border. Active and Primary are not reused as Pick state. The controller
resolves each presented tile back to a native source ID that must still exist in
`MainWindow.documents` and the captured/current Selected authority. Split and
Difference derived tiles remain non-pickable. A presented Difference uses the same
fixed header-role width but shows a neutral `QLabel` **Derived** badge with no focus,
check state, or Pick signal, so viewer reuse cannot accidentally expose source-only
curation intent on a derived document.

Pick/Unpick/Clear Selection only mutate the temporary ID set and tile/control state.
They do not call `_ensure_loaded()`, touch source LRU/protection, create
preload/foreground promotion, generate gained previews, change source generation,
issue numerical analysis, calculate/reconcile Difference, or invalidate Difference
cache. Off-page picked sources may therefore be nonresident and unprotected.
`Analysis Working Set` remains Current Comparison Page and explicit Difference-pair
ownership remains feature-local.

**Keep Selection** is the only curation operation that mutates Selected. Production
composition installs `ui.difference_curation_lifecycle.DifferenceCurationLifecycle`
after `ReviewSelectionController` to apply the owner-final Difference lifecycle at
that commit boundary without moving Difference numerical/cache ownership out of the
existing panel/MainWindow paths.

When Keep succeeds, any active Difference is closed unconditionally before Selected
mutates. The adapter first delegates visible-result teardown to the existing PR #32
path, then clears active Difference document/provenance bindings and stale reusable
viewer references and applies the ordered kept IDs through the inherited
`_select_document_ids()` lifecycle. Toolbar `Diff` remains unchecked after the
mutation. It is then re-evaluated against the resulting Current Comparison Page:
if the panel's current A/B pair is still page-owned and its generation-keyed map is
cached, `Diff` is enabled for explicit cache reactivation; otherwise it is disabled.
No cached result is shown merely because Keep or selection rebinding retained A/B.

Keep is a presentation/binding reset, not a cache invalidation. It never purges the
generation-aware Difference Map Cache, changes source generations, or adds
curation-owned source residency/preload authority. Current Comparison Page
derivation, stale-slot clearing, source loading/residency, Files selection,
first-result Active state, and analysis rebinding remain ordinary selection behavior.
Zero picks prevent the Selected mutation.

The same lifecycle adapter separates passive selection from the two explicit ways an
active Difference may be established. During passive selection/page renders, it
suppresses MainWindow's legacy cached-display promotion and implicit calculation hooks
while still allowing DifferencePanel inputs/metrics to rebind; pair selection alone
never displays a Difference. Explicit **Calculate** remains the numerical command: it
validates the current A/B pair, performs generation-aware cache lookup, reuses a hit or
runs the asynchronous calculation on a miss, and `result_ready` establishes the active
Difference document/provenance. Separately, when an already-cached panel A/B pair is
owned by the actual Current Comparison Page, an explicit toolbar **Diff** click may
bind and display that cached map without calling the numerical Calculate path.

Toolbar `Diff` therefore has three states. With no active result and no actionable
current-page cache it is disabled. With an actionable cached current-page pair it is
enabled and unchecked; checking it explicitly binds/displays the cached result without
map recomputation. Once an active result is bound, the toolbar is visibility-only:
uncheck hides that same result and recheck shows it again. A stale DifferencePanel pair
from a previous selection is never actionable when Current Comparison Page has fewer
than two sources or does not contain both A/B documents.

External selection-oriented mutation is the invalidation boundary. Programmatic
`_select_document_ids()` / selected-document removal adapters and the
`DocumentListWidget` pre/post selection/removal signals ensure a captured baseline
is cleared before or with a different logical Selected membership change while
preserving MainWindow's existing mutation authority. The safe ordering is:

```text
invalidate captured curation baseline/Pick Set
    ↓
existing MainWindow Selected mutation
    ↓
curation UI resync
```

Registration-only folder input does not invalidate captured curation state because
it does not mutate Selected. Temporary curation state is not persisted; Settings
schema remains v5 at the P4-A boundary.

## P4-B Comparison Set persistence boundary

P4-B adds an external durable artifact without introducing a second runtime ownership
model. `core.comparison_set.ComparisonSet` is Qt-free and runtime-document-ID-free;
`io.comparison_set_repository.ComparisonSetRepository` owns schema validation and
atomic JSON persistence; `ui.comparison_set.ComparisonSetController` bridges the
artifact to existing MainWindow registration/selection/layout/Active/Primary paths.

The artifact contract is:

```text
.pixelscope JSON v1
    ↓ validate kind/schema/field types/path identities/RAW metadata
ordered absolute native-source paths
    ↓ normal registration path
logical Selected
    ↓ saved Active + Selected ordering
Current Comparison Page        # derived, never serialized
    ↓ applicable saved Primary + layout
Presented
    ↓ existing foreground/residency lifecycle
Resident when required
```

`schema_version = 1` and `kind = "pixelscope-comparison-set"`. Persistent source
identity is a normalized **absolute local path**. The repository rejects blank or
relative source/Active/Primary identities before normalization; v1 performs no
relocation/fuzzy resolution. This is deterministic but machine/path-layout dependent
and means a shared artifact can reveal local filesystem paths.

Durable state is intentionally narrow: ordered logical Selected native-source
references, optional selected Active, optional applicable page-local Primary, stable
layout mode, and minimum resolved RAW profile metadata needed to reconstruct a RAW
source. Runtime `document_id`, Current Comparison Page/page offset, and P4-A Pick
state are not durable identity.

Save is metadata-only with respect to runtime resources. It serializes logical
Selected rather than temporary Picks, does not call `_ensure_loaded()` for off-page
members, does not force unresolved RAW resolution, does not alter Picks, and does not
acquire source residency/protection/LRU ownership. If Keep Selection has already
changed logical Selected, the curated subset is naturally what is saved.

Open validates the entire artifact before logical workspace mutation. Loadable
sources use `_register_input(..., resolve_raw_profile=False)` so registration remains
lazy. Saved resolved RAW profile metadata is installed before foreground use;
unresolved RAW remains unresolved. The saved Active ID seeds the existing selection
lifecycle so Current Comparison Page is derived from Active + saved ordering; only
then is an applicable saved Primary restored. Unrelated Registered documents remain
registered. Partial missing paths are tolerated, zero-loadable input is a no-op, and
corrupt/wrong-kind/future-schema/semantic-invalid artifacts do not begin source
registration or foreground loading.

Comparison Set persistence owns none of native source arrays, source
residency/LRU/protection, Difference maps/cache, preload plans/workers, foreground
promotion, Display Gain state/previews, Statistics/Histogram/Line Profile/Difference
request state, worker/token/generation state, Split/Difference derived documents,
transient zoom/pan, ROI/Line state, or temporary curation. Settings schema remains
v5 at the P4-B boundary because `.pixelscope` is an external artifact rather than an
`ApplicationSettings` migration.

### P4-C/R3-B current Session UI authority

Current writes and production restore are Session v1. `core.comparison_set.Session`
owns the durable domain, while `ComparisonSetRepository` writes only
`kind = "pixelscope-session"` and retains the legacy P4-B kind as a read adapter.

At the UI boundary, `ui.comparison_set.SessionController` retains shared capture/menu
mechanics and the legacy restore implementation. `SessionControllerBase` names that
role explicitly. Production composition calls only `ui.session.install_session`, which
installs the transactional `ui.session.SessionController` as
`window.session_controller`. Production composition coverage locks that concrete type.
`RecentEntriesController` accepts the shared base so the retained P4-B
`install_comparison_set` compatibility composition remains valid.

`window.comparison_set_controller` remains a narrow P4-B compatibility facade over the
same production controller. It shares the repository and all operations but preserves
the legacy `open_from_path` selected-count return view. It is not a second persistence,
restore, menu, Recent, or runtime owner. No Session/Comparison Set field, byte format,
validation, transaction, or restore order changes at this boundary.

## RAW profile-resolution boundary

RAW and ordinary images share the same user-facing image-open command but retain
format-specific decoding policy internally.

For direct RAW image input, `_register_input(..., resolve_raw_profile=True)` keeps
the existing P3-D contract before direct-file registration:

- valid same-basename sidecar → parse/validate and preserve confirmation plus
  exact/minimum-size policy;
- no sidecar → editable `RawOpenDialog`;
- invalid sidecar → warning then editable fallback;
- cancel → no new direct-open RAW document;
- multiple RAW inputs → each resolves independently;
- existing RAW path retains document identity and may be marked pending for reload
  with corrected profile metadata.

Folder registration uses `_register_input(..., resolve_raw_profile=False)`. It
records the RAW path and deterministic sidecar path but does not show a dialog or
decode the source.

A folder-registered unresolved RAW does not prompt/decode merely because it belongs
to Selected or the temporary Pick Set. Off-page Selected/Picked RAW stays pending
and unprotected. When it enters Current Comparison Page, `_ensure_loaded()` becomes
the foreground profile/load boundary.

Comparison Set open uses the same lazy registration boundary. When saved resolved
RAW metadata exists it is restored before foreground use; when no resolved metadata
was saved, the RAW remains unresolved and follows the inherited foreground prompt
path. Saving never resolves RAW merely to populate the artifact.

`_raw_profile_prompt_suppressed` defines the cancel retry boundary: one foreground
attempt prompts an unresolved RAW at most once. Cancel leaves the document pending
and starts no worker; passive rerenders do not immediately prompt again. Explicit
foreground intents such as page/selection navigation clear suppression for the
required current-page document(s) and may retry.

Unresolved RAW is skipped by speculative preload because `_refresh_preload_plan()`
requires an existing resolved RAW profile before constructing a RAW preload
worker. P4-A adds no Comparison Page/Pick Set preloading; preload remains exclusively
Folder Position +1.

`RawProfile` JSON migration remains the durable compatibility boundary. P4-A adds
no profile-library persistence, profile schema version, last-profile reuse,
size-only/fuzzy matching, sensor inference, or automatic Black/White estimation.

## Workspace and Folder Position

Files groups documents by parent folder in natural filename order. Folder catalog
membership and active comparison membership are independent.

`_folder_navigation_selection()` derives Folder Position only from currently
Selected documents. It accepts one to six Selected documents from distinct
folders. `FolderNavigationPlan` is the single index authority for PageUp/PageDown
and next-position prediction. Other registered folders do not participate.

`Selected > 6` makes Folder Position unavailable. PageUp/PageDown remain Folder
Position shortcuts and become a no-op with compact status; the current page is not
partially moved.

A valid PageUp/PageDown plan for `Selected <= 6` atomically replaces Selected with
the corresponding previous/next members while preserving the existing Folder
Position view/overlay and preload/promotion contract. If a curation baseline has
been captured, that Selected replacement first invalidates the temporary baseline
and Pick Set. Endpoint or invalid-member plans remain no-ops.

Issue #77 WP-B adds a separate Qt-free `FolderComparisonBootstrapPlan`. Given a
currently Selected anchor, the explicit registered-folder order, and the existing
natural per-folder document sequences, it identifies unselected folders that contain
the anchor's exact ordinal. Directional planning chooses the nearest eligible folder
strictly before or after the anchor without wrapping; a short folder is skipped rather
than paired at another position.

`MainWindow` appends one planned target only through `_select_document_ids()` and caps
bootstrap at six distinct-folder Selected sources so the result remains valid Folder
Position input. The Files context submenu supplies an explicit selected-image anchor;
Alt+PageUp/Alt+PageDown uses active, focus, then current Selected priority. Folder rows,
Difference, registration, and preload acquire no new authority. Plain PageUp/PageDown
and `FolderNavigationPlan` retain exclusive atomic Folder Position movement ownership.

## Display Gain architecture

P3-B separates generic display gain from RAW metadata policy; P3-C generalizes the
same presentation lifecycle to ordinary Gray/RGB/RGBA and split-channel views.

```text
display = anchor + gain * (source - anchor)
```

`core.display_transform` owns scalar-anchor affine math and knows nothing about
`RawProfile`, Bayer patterns, or UI state. Gain/range mapping is fused in float32
where possible, avoids serial full-frame temporaries and float64 promotion, works
on channel views, clips only at final display conversion, and never mutates source.
For uint8 inputs, non-identity conversion evaluates the same float32 mapping on
256 codes and indexes that table rather than allocating a full-frame float32
working image. Final uint8 previews bind to pyqtgraph with no levels mapping;
the GUI paint path consumes those already-converted display codes directly.

`core.raw_display` selects RAW effective-full-scale and Black-derived anchors.
`core.bayer` applies per-CFA anchor/range operations on parity-plane views instead
of constructing a full-size Black map. Ordinary Gray/RGB use anchor 0; RGBA gains
RGB only and preserves canonical alpha. Difference is excluded because it owns an
independent presentation Gain.

Display Gain is presentation-only. `ImageDocument.source`, pixel inspection,
Statistics, Histogram, Line Profile, Split Channel data, Difference, source
residency, Difference cache identity, and Pick identity are independent of it.

The canonical 1× preview is reused directly. Gain >1 derives viewer-local preview
from already resident native source on the shared numerical pool. Request identity,
generation, source/preview identity, requested gain, and visibility gate result
acceptance. Hidden viewers release obsolete derived buffers.

## Settings boundary

Frozen `ApplicationSettings` plus `SettingsRepository` own versioned application
preferences. Workspace layout/session QSettings remain separate.

Current schema version 7 owns only Base/Core application preferences: RAW JSON
confirmation, exact RAW size, default Open/Export directories, Difference
Threshold/Gain, Difference Map Cache MiB, Decoded Source Memory MiB, preload
enablement, and the other generic settings defined by `ApplicationSettings`.

Historical schema-v6 `settings/remote_iqa/*` keys are no longer a typed Base
`ApplicationSettings` field. They are treated as extension-owned legacy keys:
Base ignores and preserves them rather than interpreting, migrating, or deleting
their provider/storage configuration. Provider endpoints, credentials, storage-root
mapping, staging policy, and other real IQA configuration belong to the downstream
extension.

`Reset Settings` resets only Base schema-owned application preferences. It does not
claim ownership of extension settings, and workspace-layout reset remains separate.
The pre-extraction P5-C schema-v6 Remote-IQA settings contract is retained only as
historical repository evidence.

## Thread and request lifecycle

Foreground image loading uses a dedicated max-two pool. Preload uses a separate
max-one pool. Numerical analysis/display work uses the bounded shared numerical
pool.

Folder registration owns a dedicated max-one discovery pool and uses a two-phase
window-close protocol. The first close request atomically revokes registration
authority, clears queued requests, advances the generation, and cancels the active
worker without joining it on the GUI thread. If discovery is still physically
running, the registration close filter consumes repeated close requests and lets the
Qt event loop continue until that dedicated pool is idle. It then reissues exactly
one final close so ordinary `MainWindow.closeEvent()` teardown runs only after the
registration worker can no longer use the window. An already-idle pool proceeds
directly to the ordinary close path. Cancellation remains advisory; generation and
closing-state checks reject late discovery and registration callbacks throughout the
drain.

Registered documents begin as lightweight pending documents. Foreground load
correctness depends on document ID, load token, generation/input identity, worker
registry, and stale-result rejection. Cancellation is advisory; result acceptance
is authoritative.

Selection/page presentation triggers `_ensure_loaded()` only for Current Comparison
Page requirements. Registration and off-page Selected/Pick membership alone do not
decode unrelated images. `_selected_load_batch_complete()` uses the Current
Comparison Page rather than an independent first-six slice.

A pending Current Comparison Page navigation anchor remains selected while
other tiles publish decoded pixels. Automatic Active fallback waits for that
anchor while it can still load; an explicit activation of another ready tile
remains authoritative. A failed or profile-suppressed anchor permits normal
ready-tile fallback. Registration idle is not a foreground decode barrier, and
worker completion order must not become an implicit navigation gesture.

Comparison Set Save does not schedule load/analysis work. Comparison Set Open only
re-enters normal registration/selection/page foreground authority after full artifact
validation; it does not restore workers/tokens/generations from disk.

Statistics/Histogram request identity includes generation and operation parameters
so rebinding an unchanged request does not restart work. Line Profile caches by
generation and line coordinates. Pick/Unpick/Clear Selection do not rebind those
numerical requests.

Pending Histogram requests retain the last painted graph with a `Previous result`
context label, but clear `last_results` and hover series so it cannot be consumed
as current analysis or exported as a current Histogram. A genuine clear removes
the graph. Plot layout is retained while pane count is unchanged; synchronous
replacement prepares curves, axes and range before first show. Fixed axis gutters,
the reserved Histogram context row and the Analysis activity rail avoid result-time
geometry shifts. Numerical/cache/request/lifecycle ownership remains unchanged.

## Source residency boundary

`ResidencyManager` owns exact native `ImageDocument.source.nbytes` accounting, LRU
order, protected eviction planning, and bounded diagnostics. `MainWindow` owns
actual document mutation and Files-state updates.

P2 established protected soft-budget LRU semantics. P3-D refines the generic
selection owner for arbitrarily large logical selections: **Selected membership by
itself is not protected**. P4-A adds the same non-authority rule for Pick membership.
`MainWindow._residency_protected_document_ids()` protects Current Comparison Page
plus correctness dependencies, including foreground-load, promoted-preload,
Difference pair/result dependencies, and non-reloadable sources.
Selected/Picked-but-off-page sources may be evicted and return to normal pending /
reload state without losing Registered, Selected, or temporary Pick identity.

The budget remains soft: protected sources may exceed it, including one required
source larger than budget. Only unprotected resident sources are evicted.

Registration and Pick membership do not add residency bytes. Comparison Set Save is
also not a residency owner, and opening a large set does not protect all saved
Selected members: only the derived Current Comparison Page plus inherited correctness
dependencies own protection. Eviction clears reloadable native source and
source-local caches, returns the document to pending, and preserves its catalog
identity. Preview arrays, Qt textures, Display Gain buffers, Difference maps,
split-channel derivatives, temporary curation ID sets, Comparison Set metadata,
worker temporaries, and process RSS are outside decoded-source accounting.

## Preload and promotion boundary

Preload remains tied to the predicted `+1` Folder Position of a valid one-to-six
Selected Folder Position set:

- direction +1 only;
- depth exactly one Folder Position;
- max-one preload worker;
- max-two normal-load workers;
- speculative start only when foreground loading is idle.

An exact matching physically RUNNING preload may transfer logical authority to
foreground without duplicate decode. Eligibility includes exact document,
generation, source-path, RAW-profile, exact-size-policy, and token identity plus
non-resident/running/not-cancelled state.

Promoted success/failure delegates once to normal foreground paths. Folder
registration or Pick membership alone does not create new speculative work;
unresolved RAW without a profile is not preloaded. Comparison Page navigation
starts no new speculative page preload system; sources needed for a newly foreground
page use normal foreground requirements. Comparison Set Save/Open introduces no
Selected-wide or Comparison-Page-ahead preload system.

## Difference boundary

`difference_compatibility()` owns family compatibility and native-versus-normalized
domain selection.

- Equal effective bit depth keeps compact native Difference and effective full
  scale.
- Mixed depth independently normalizes each native source and stores one canonical
  float32 absolute map in `[0,1]`.
- Normalized metrics are bounded/chunked; P95/P99 use the deterministic 65,536-
  level histogram contract.
- `CachedDifferenceMap` stores domain/data-range/family/layout/Bayer metadata while
  retaining order-independent generation-pair identity.
- Difference cache ownership remains independent from source residency and from
  derived presentation visibility.

Difference panel inputs default to the Current Comparison Page, while the panel's
explicit Image 1/Image 2 pair remains feature-owned authority. Temporary Pick Set
is not a Difference input authority and Pick/Unpick/Clear Selection does not
calculate, reconcile, or invalidate Difference. Difference never consumes general
Display Gain, RAW Black/White metadata, `DisplayTransform`, or preview pixels.
Folder-only registration does not invalidate Difference cache or presentation
because it does not change Selected/current-page lifecycle.

The DifferencePanel remains the numerical/cache authority. An explicit Calculate
validates its current A/B pair, constructs the generation-aware cache key, reuses a
cached map on hit or dispatches the existing asynchronous numerical path on miss,
and emits the successful result through the existing MainWindow presentation path.
For a six-source page, an explicit-Calculate cache hit and a fresh asynchronous
result share the same Diff-only Single View presentation and workspace-restore
contract.

Difference presentation publishes spatial sampling metadata alongside the exact
settled numerical/preview identity without changing the established result signals.
`MainWindow` stores the native array, preview, mapping, and sample-channel metadata as
one derived-document update. YUV U/V and Bayer channel Difference therefore occupy the
full reference viewer extent while cache shape, metric cardinality, and PNG export
remain native-sized. Spatial metadata is not a Difference cache key, residency owner,
or persisted Session field.

Difference is a derived presentation rather than a Registered/Selected/Pick identity.
`DifferenceCurationLifecycle` defines the P4-A integration boundary: Keep always
closes any active Difference before Selected changes, clears active
`_difference_document` / `_difference_source_ids` binding, and preserves the
Difference Map Cache and source generations. Passive rerenders cannot promote a
cached map or implicitly calculate Difference. After rebinding, an unbound cached
Difference is actionable only when the panel has a valid A/B pair and both pair
sources belong to the actual Current Comparison Page; zero Selected, a one-source
page, or stale off-page selector state cannot enable toolbar `Diff`.

An explicit **Calculate** may establish an active result from either a cache hit or a
fresh calculation. In addition, toolbar `Diff` may establish an active presentation
only from an already-cached actionable current-page pair: the click binds/renders the
cached map and never dispatches Difference numerical work. Pair selection alone remains
passive and never displays the cached map. Once a result is active, toolbar `Diff` is
visibility-only for that exact bound result.

No curation-specific Difference numerical algorithm, cache, source generation, or
residency owner is introduced. Comparison Set persistence does not serialize or
rehydrate Difference inputs, maps, cache entries, or presentation state.

## RAW decode/display boundary

`RawProfile` separates storage format, unpacked container, effective bit depth,
endian/alignment, dimensions, stride/offset, Gray/Bayer layout, Bayer pattern,
Black Level, and White Level. MIPI RAW10/12/14 retain fixed packing rules. Decoding
returns native grayscale/Bayer mosaic arrays in `ImageDocument.source`.

RAW display policy remains:

- native effective full scale at 1×;
- 1× does not subtract Black or use White as display maximum;
- gain >1 uses `B + G * (X - B)`;
- Gray scalar Black is the scalar anchor;
- schema-compatible Gray tuple Black keeps deterministic legacy global anchor;
- Bayer tuple Black uses R/Gr/Gb/B parity-specific anchors;
- split Bayer planes use the corresponding named anchor;
- no full-frame Black map;
- float32 fused affine processing where possible;
- clipping only at final uint8 conversion;
- White Level remains metadata only.

Demosaic, white balance, CCM, tone mapping, processed-RAW analysis, optical-Black
estimation, and profile suggestion remain outside the current boundary.

## Historical P5-A schema-v1 published-result boundary

The following path remains supported only as explicit historical/read-only schema-v1
compatibility:

```text
manifest.json publication marker
    → iqa_reader schema-v1 identity/publication/path/NPZ validation
    → immutable Result / Scene / Source / Attribute / Comparison domain
    → lazy compact Scene load
        → iqa_math historical W/S1/S2/count/valid recomposition/comparison
        → iqa_geometry continuous source ↔ analysis mapping
```

Its Tier-1/Tier-2 vocabulary and A/B-specific comparison behavior are not the current
schema-v2 architecture and are not silently changed by P5-A2/P5-C.

## Current schema-v2 result architecture

The Qt-free result path under `src/pixelscope/remote/` is:

```text
manifest.json
    → iqa_result_reader.load_result() canonical version dispatch
        ├─ schema_version 1 → iqa_reader historical read-only Result
        └─ schema_version 2 → iqa_v2_reader.load_result_v2()
                                 ↓
                         COMPLETE or PARTIAL manifest
                                 ↓
                         manifest structure + summary.npz
                                 ↓
                              ResultV2
                       / PartialResultV2
                                 ↓ explicit Scene demand
                         load_grid_scene(scene_id)
                                 ↓
                         bounded Scene grid NPZ
                                 ↓
                         iqa_v2_math local
                         target/reference comparison
```

Schema-v2 ordinary open is summary-first: filesystem I/O is limited to
`manifest.json` and `summary.npz`. Deferred Scene-grid/detail references receive path
syntax validation; `load_grid_scene()` owns resolved containment, existence,
archive/member/dtype/shape materialization, and grid numerical consistency. Optional
detail references remain opaque until a later typed P5-D consumer contract.

Identity remains explicit:

- `variant_id` = ordered comparison/Reference slot;
- `source_id` = concrete source identity, reusable only with identical immutable
  path/hash/dimension metadata;
- `scene_id` = Scene identity;
- `measurement_context_id` = deterministic Scene measurement-context fingerprint.

Every published successful Scene—COMPLETE or PARTIAL—binds every declared variant
exactly once and obeys the same exact cross-variant SceneGeometry/GridGeometry and
numerical invariants. A failed/cancelled requested Scene is represented by the
PARTIAL outcome list and is absent from published `scenes[]`; PixelScope never
publishes an incomplete successful Scene.

Server-authored W/S1/S2/count/valid remain numerical authority. Scene absolute mean
is `ΣS1/ΣW`; pooled/equal-Scene Dataset summaries are distinct projections. Local
comparison owns pair-valid support, both power modes, signed target-minus-reference,
and centralized quality orientation.

### Executable PARTIAL extension

P5-C keeps `schema_version = 2` and adds ordered `scene_outcomes[]` for
`publication_state = "partial"`:

- one outcome for every requested Scene in request order;
- status `succeeded`, `failed`, or `cancelled`;
- bounded error diagnostics required for failed/cancelled outcomes;
- at least one success and one failed/cancelled outcome;
- `scenes[]` equals the ordered successful outcomes only;
- zero-success terminal jobs publish no PARTIAL result;
- all-success jobs publish COMPLETE.

The existing schema-v2 reader/math remains the only numerical authority.

## P5-B Results workspace boundary

P5-B / PR #38 is merged and owns the canonical local IQA Results path.

```text
Open IQA Result
    ↓ canonical versioned loader
summary-first ResultV2 / PartialResultV2
    ↓
Absolute Dataset/Scene presentation
    ↓ optional Reference selection
background one-Scene-at-a-time grid preparation
    ↓
canonical relative scalar results
    ↓
Dataset Overview / Scene Trend / source metadata cards
```

P5-B retains only derived scalar Reference-preparation results rather than the raw
grid corpus. Passive browsing does not mutate Files, Selected, Primary, native
analysis, Difference, source residency/preload, Session, or Picks. Scene cards are
metadata-only; native source Inspect remains P5-D.

## P5-C storage and submission architecture

### Portable shared-storage identity

Machine-local root configuration belongs to schema-v6 `ApplicationSettings`, while
portable request/result identity is always:

```text
storage_root_id + relative_path
```

Existing sources under configured roots resolve using the most-specific matching
root. Sources outside configured roots may be staged using SHA-256 content identity.
Machine-local Windows/UNC roots are never request/result identity and server physical
paths are never persisted by PixelScope.

Staging uses independently named same-directory temporary files, resolves containment
before child mutation, rejects source/result symlink or junction escapes outside the
configured logical root, and atomically publishes/reuses the final file only after
SHA-256 verification. Concurrent publishers, including the Windows `os.replace()`
loser case, converge on the verified final identity rather than sharing one temp name.

### Deterministic request builder

Initial P5-C submit cardinality is exactly two variants A/B.

- Current Pair consumes the A/B pair of **underlying Current Comparison Page
  documents**, not Primary/Active/presented tile order.
- Folder Pair is an independent Remote-IQA batch-preparation path over immediate
  eligible files; it does not register/select/decode the whole batch locally.
- PNG/JPG/JPEG/BMP only; RAW is rejected.
- Folder pairing is deterministic NFC lexical sort + pair-by-index with equal count
  and equal pair dimensions.
- Scene IDs are deterministic `scene_000000...`.
- request source records contain logical root, relative path, SHA-256, width, height.

The request builder is Qt-free and performs preflight/hash/staging before creating an
`IqaJobRequest`. Viewer transforms and local Difference state do not participate.

### HTTP client and Jobs ownership

`HttpIqaJobClient` is synchronous/Qt-free and is always called from feature-local
workers. It owns only REST protocol validation:

```text
POST /v1/iqa/jobs
GET  /v1/iqa/jobs/{job_id}
GET  /v1/iqa/jobs/{job_id}/result
POST /v1/iqa/jobs/{job_id}/cancel
```

The UI/controller owns worker scheduling, local tracked-job records, polling cadence,
and stale callback rejection. The remote durable job remains server-owned.

Create POST is deliberately never auto-retried. One local preparation/create owner
prevents duplicate in-process submissions; ambiguous create outcomes block further
submission in that process rather than inviting a blind retry. Cooperative
cancellation reaches preflight/hash/staging and checks again immediately before the
create POST. Terminal succeeded/partial result-reference acquisition is an idempotent
GET with bounded 1s/2s/4s/8s recovery after the initial attempt. Completion never
auto-opens Results; explicit `Open Result` resolves the logical result reference
through current settings and delegates to the P5-B controller.

Client errors are classified as configuration, connection, timeout, HTTP, protocol,
or storage-resolution failures. Result-path resolution is a separate machine-local
storage operation after the server has returned portable result identity. Live
storage-root changes use revision + pending re-resolution so stale old-mapping
callbacks cannot overwrite the newest mapping.

### Folder Pair preview lifecycle

Folder Pair validation has feature-local latest-request ownership. Editing Folder A/B
while an older validation is running invalidates the old preview; stale callbacks do
not publish results, and completion of the latest in-flight validation restores the
`Validate / Preview` action. A stale older worker cannot re-enable controls over a
newer validation. This preview lifecycle does not acquire Files/Selected/current-page,
source-residency, or preload authority.

### Single IQA workspace composition

Production composition installs one IQA dock:

```text
RemoteIqaWorkspace
├─ Setup
│   ├─ Current Pair
│   └─ Folder Pair
├─ Jobs
│   ├─ Cancel
│   └─ Open Result
└─ Results
    └─ existing P5-B IqaWorkspaceWidget/controller
```

This composition does not create a second result parser, source catalog, or analysis
working set.

### Debug harness separation

`PIXELSCOPE_REMOTE_IQA_DEBUG` gates contract-validation tools that are not production
server architecture:

- Request Inspector runs the production request preparation path and stops before
  POST;
- Replay JSON injects bounded logical terminal-job/result records without HTTP;
- deterministic fake result generation reuses the canonical v2 fixture writer and
  validates through the canonical loader;
- the localhost `ThreadingHTTPServer` uses real socket HTTP to exercise the production
  client and fault/retry paths but performs no IQA computation.

A future real GPU server plugs into the same REST/logical-storage contract rather than
requiring a separate PixelScope transport architecture.

## P5-C lifetime boundaries — complete / PR #42

PR #42 now implements the lifecycle/resource hardening that was previously tracked as
merge-blocking:

- concurrent staging and resolved containment before filesystem mutation;
- cooperative preflight/hash/staging cancellation plus a final pre-create checkpoint;
- one in-flight local create owner and explicit ambiguous-create/no-blind-retry policy;
- settings mapping revision + pending re-resolution so newest result-path mapping wins;
- latest Folder Pair preview ownership so input edits cannot permanently disable
  validation;
- production-composition regressions for Current Pair A/B page-order authority and
  Folder Pair isolation from Files/Selected/current page/residency/preload.

These guards remain feature-local and do not redesign P2 source residency/preload or
P5-A2/P5-B numerical/result ownership. P5-C merged as PR #42.

## P5-D/P5-E/P5-F composed lifetime boundaries — implemented

P5-D is the only explicit verified native Inspect/Return bridge. P5-E wraps the same
canonical P5-B open path with bounded historical locator/identity/Provenance state and
does not acquire Files/Selected authority. P5-F preserves those boundaries while
separating three resource domains:

- local Statistics/Difference analysis uses the established analysis pool;
- P5-B Result/Reference, P5-D verification/spatial, and P5-E historical resolution use
  one application-owned fixed max-two Remote IQA file/result pool;
- P5-C job operations retain their separate fixed max-two pool.

Production HTTP operations use lazy per-worker physical client checkout. Queued work
cleared before execution owns no physical client; executing leases drain during
shutdown. No raw-grid cache, speculative preload, adaptive polling, generalized retry,
or concurrency-policy change was introduced. R may make injection/composition explicit
but must not change these lifetime policies.

## Historical R1 application composition seam — retired in Issue #121 Slice 8

This section records the pre-extraction P5 composition for implementation archaeology. Current production composition authority is the Core/Reference split documented in `iqa/IQA_HANDOFF.md` and `iqa_reference/README.md`; the concrete Remote-IQA chain described below is no longer present in MAIN source.


`src/pixelscope/app/application.py` remains the production composition root. Its local
presentation/workflow installation stays in `_compose_main_window_presentation`, while
the Remote IQA feature chain is isolated in `_compose_remote_iqa` with its existing
application-owned result pool and transport pool passed explicitly.

After Session/Recent/analysis-export and the other local owners are installed,
`ui.workflow_polish.install_workflow_polish` composes UI-only shortcuts, context-menu
delegation, dock chrome, stable/expanding label geometry, and empty-state presentation.
It delegates registration, selection, page-local Primary, removal, Difference, and
analysis work to the existing owners rather than introducing parallel authorities.

The Remote IQA installation order is a behavior contract, not incidental formatting:

```text
P5-C submission/jobs + transport lifetime
    ↓
result mapping/retry/setup/debug hardening
    ↓
P5-D explicit native Inspect + settings observer
    ↓
P5-E historical open + Provenance observer
```

This seam does not replace `MethodType` wrappers, reconnect signals, change any
controller method, or alter settings/open/shutdown order.

## Historical R2 Remote IQA result-pool ownership — retired in Issue #121 Slice 8

The ownership notes below describe the retired P5 runtime and are preserved only as historical lifecycle evidence. Current MAIN owns only generic application pools plus the public/reference contract surfaces.


Production creates the fixed max-two Remote IQA result/file pool before `MainWindow`.
`MainWindow` passes that pool into the P5-B Result controller constructor, and the R1
composition seam forwards the same dependency into the P5-D Inspect and P5-E history
installers. Each controller therefore has its final pool from construction; application
composition no longer mutates private `_pool` state after installation.

The controllers retain a read-only `pool` ownership view for composition and contract
tests. Direct non-production construction may still omit the dependency and use the
established analysis-pool fallback. Idempotent P5-D/P5-E installation returns the
existing controller only when an explicitly supplied pool has the same identity; a
conflicting pool fails instead of silently splitting result-side ownership.

Production initializes the already-existing analysis pool before the Remote IQA pool,
then constructs `MainWindow`. This retains the pre-R2 `aboutToQuit` clear/wait order
(local background pools, then Remote IQA) while still injecting the final P5-B pool at
construction. R2 does not change pool sizes, the separate P5-C job-operation pool,
worker start/cancel behavior, stale-result guards, HTTP checkout, or installer/wrapper
order.

## R3-A pre-P5 Remote scaffold boundary

The initial-release `evaluation_client.py`, `mock_client.py`, and `schemas.py` formed an
isolated `/v1/jobs` sketch. They were never exported by `pixelscope.remote`, imported by
production, or connected to the canonical P5 result/job architecture. R3-A removes that
dead implementation and its self-only test so `remote` exposes one supported IQA stack.

This removal does not affect P5-A historical schema-v1 Result compatibility, whose
authority remains `iqa_domain.py`/`iqa_reader.py` plus
`tests/unit/test_remote_iqa_v1.py`. It also does not change the P5-C `/v1/iqa/jobs`
transport or P5-F compatibility probe. The original endpoint sketch remains clearly
marked historical/unsupported in `server/api_contract.md`; current server/transport
authority stays in `iqa/legacy/REMOTE_IQA_CONTRACT.md`.

## Runtime diagnostics and release boundaries

`RuntimeDiagnosticsSnapshot` is frozen, deterministic, bounded, sanitized, and
observation-only. The sole product surface is **Help > Copy Diagnostics**; no live
monitor/timer is introduced.

Canonical application icon assets are package resources and source-run Windows
identity is established before QApplication creation. PyInstaller executable icon
binding, shortcuts, installer identity, signing, updater, and final distribution
remain P7. Remote REST/client boundaries remain independent of widgets. All APIs
target CPython 3.10.

## Named Review production ownership

Memo list decorations are owned by each ImageViewer, excluded from auto-range and
mouse interaction, cleared on source replacement and disposed during explicit
viewer teardown. The coordinator publishes only its attested capture bindings or
the restore authority's explicitly verified runtime ID/generation bindings.
Canonical render completion republishes decorations across Single/Multi View;
there is no filename matching, additional ROI authority or numerical request.

Save now stages one folder generation: metadata-only `.pxmemo`, root HTML and
relative `src/` assets. `io.memo_folder` validates bounds, paths, reparse points,
file/directory inventories and hashes, syncs staged files and compares revisions
before publication. Failed installation restores the old folder; failed rollback
retains its recovery copy. `io.memo_report` is a staging helper, not a separately
committed product output. Crop PNGs retain exact recorded bytes with no text/margins.
Repeat saves retain the root directory, back up validated files, skip unchanged
assets and commit metadata last. Derived HTML supports in-place writes under
Windows write-sharing/non-delete-sharing handles. Genuine write locks still fail
with rollback. Concurrent readers may reject intermediate inventories; this is
not a crash-atomic whole-folder transaction. ZIP loading retains its
strict old/current renderer validation, while new maps validate asset digests.
Post-publication cleanup failures return the committed revision and a cleanup
warning rather than overriding success; only pre-publication failures keep the
old revision. Staging names are isolated from user folder names.

The coordinator may apply a live Memo ROI through the canonical shared-ROI owner
only when its explicit source ID/generation bindings match the resident ready
comparison page. The restore controller records this owner-applied selection after
revoking old callbacks; no source registration, viewport/layout reconstruction or
native verification is started. ImageViewer.fit_roi uses canonical physical zoom
to fit ROI context, shifting near image edges. MultiCompareView owns one fitting
transaction with range-sync forwarding suppressed and restores its prior flag.
Sync On uses the minimum fitting physical scale across tiles and a common center
inside all ROI-visible intervals before canonical range propagation; Sync Off fits
independently. Unequal focus layouts preserve the Sync scale/center contract.
Other cases retain the verified restore path. Memo has no crop
preview or coordinate summary, and missing originals provide no fallback image.
Memo's owned common dock title is quiesced before shutdown. The panel paints its
background, and its application-scoped QAction shortcut is associated with both
the main window and the floating dock.

Memo's explicit recording toggle gates user-ROI capture independently of note
navigation/editing. Hiding/off cancels capture epochs and pending statistics/ROI
retries; reopening/on never replays a previously drawn ROI. A QListWidget-owned
WidgetShortcut QAction handles batch Delete without intercepting text-editor Delete.
ExtendedSelection provides Ctrl+A; deletion clears analysis ROI and selects one next
remaining record. Hidden docks clear analysis ROI/passive boxes but retain notes.
MainWindow's user Esc/analysis Clear intent emits memo_roi_cancelled before its
existing clear_roi path; coordinator cancels capture/restore and deselects the note.
Internal restore clear_roi does not emit that user-intent signal, avoiding recursive
self-cancellation. Clearing the analysis ROI may still schedule normal analysis.

Bootstrap installs the window-owned Named Review coordinator after W05/W06.
`MainWindowReviewRestoreAuthority` reuses canonical registration, generation,
selection/page, profile, ROI/Line and physical-view owners; it does not create a
parallel Session manager. Source attestation and verification run in bounded
workers. Historical DTOs contain no QWidget, live source array or worker ownership.

MainWindow forwards foreground success/error and viewer first-paint, physical
geometry and display-preview completion only to the current pending restore epoch,
with reentrancy/close guards. Navigation revokes that epoch. Coordinator shutdown
precedes viewer disposal. W04 applies settled physical view intent; only after
Applied does the adapter mirror Sync into the QAction with signals blocked and
refresh action states, avoiding a second range mutation. Source/recipe restoration
does not authorize Difference Calculate or live historical metrics. See the
[W09b integration acceptance](exec-plans/active/issue-210-w09b-owner-acceptance.md)
for concrete native Windows evidence and remaining independent-review limits.

Memo list navigation calls flush_pending_analysis after canonical ROI application.
The existing producer/delegate owns native Statistics+Histogram cache keys/results;
no Memo cache or historical numeric injection is introduced. Canceled stale workers
are detached before replay; normal task/signature fences reject late callbacks.
The accessible QCheckBox pill switch is disabled without ready selected sources.
Routine footer status is diagnostic only; IO failure warnings remain visible.
Successful save dispatches the root HTML via QDesktopServices after publication.

The owned Issue77UiDesignFollowup controller handles Region resize/show/font events
with an idempotent ROI-summary reflow. Width need is derived from font metrics,
existing label/Edit sizes and layout margins; no new minimum sidebar width or
runtime method replacement is added. Reflow retains the same widgets and only
moves grid items, with no ROI application, source registration or numerical request.

The Qt-free source_presentation.contextual_display_label formats analysis context.
It retains resolved/custom display_name and adds legacy parent context only when
that name equals the path basename. It does not parse tags, rerun alias resolution
or establish source identity. Statistics, Histogram titles and Line Profile share
this adapter instead of each prepending source_path.parent.name.

MultiCompareView.set_documents snapshots measured physical zoom and reference
center before synchronized preserve-view relayout. It reapplies them with the
canonical ImageViewer.set_physical_zoom under its range-sync guard after target
document ID/generation/source versions are checked. It does not remeasure an old
range in a new viewport to determine preserved scale. Saved-range restore keeps
its separate existing semantics. RAW auto-fit caps its client height using the
available screen and native chrome; its body remains scrollable and user resizing
remains authoritative. Neither change adds QObject ownership or worker retention.

Memo label collision placement is local to ImageViewer in scene-pixel coordinates.
It uses the existing range/geometry lifecycle, ignores plot auto-bounds, and never
changes ROI or numerical requests. Its stable range callback is disconnected on
graphics disposal. Candidate fallback is lazy and bounded by visible viewport
space; no new QObject helper graph, timer or cache authority is installed.

Memo HTML version-three styling derives from frozen v2/legacy renderers. Historical
ZIP validation accepts only exact known renderings; presentation changes must not
retroactively change those trusted templates. Frozen baseline archives and a
report-tampering test with recomputed manifest digest guard this boundary. Folder
map/schema, preview pixel data and Statistics CSV generation remain unchanged.

Memo HTML v4 presentation is isolated in io/memo_html_presentation.py. Frozen
v3/v2/legacy renderers remain exact historical ZIP-validation alternatives. The
only executable report script is a constant SHA-256 CSP-pinned, explicit-click
copy helper; user text is never interpolated into JavaScript. Crop downloads
resolve to the same stored bytes as displayed images after folder publication.
Statistics tables escape the existing CSV output without recalculating values.

Late Memo Statistics inclusion validates resident source ID/generation and exact
ROI/source order/channel before copying the current-presented token snapshot.
ReviewLibrary.attach_analysis replaces only evidence on the same immutable Finding;
ReviewDocument retains interpretation/fingerprint validation. Pending attachment
uses analysis_settled and canonical cancellation, with no new timer or worker.
V5 compact presentation retains exact v4 ZIP validation via compact=False.

Memo HTML v7 freezes the complete v6 renderer for exact prior ZIP validation.
The HTML report now renders a single source-by-channel native Statistics table,
with per-metric signed direction/delta relative to the first image; this is
presentation-only and never changes the evidence CSV's precision or native
sample definitions. Display precision is bounded to four decimal places.
CSV downloads share the accessible icon affordance and align to the Statistics
section's bottom-right. A separate Qt-free `io/memo_preview_metrics.py`
computes bounded, read-only PSNR of the **recorded 8-bit preview PNG samples**
(peak 255, identical shape/channel layout required) during offline report
generation. It does not read originals, register images or modify numerical
native Statistics; MSE is pooled across three channels or grayscale and
noncomparable/absent previews are explicitly N/A. Both zip and folder report
paths use this presentation, while historical v4/v5/v6 ZIPs remain verifiable
against frozen templates.

Current Memo HTML v10 retains frozen v5-v9 renderers in addition to the earlier
exact ZIP validation alternatives. A constant CSP-hash-pinned asset click handler
opens only escaped report-relative assets in a new tab; non-navigating buttons
preserve the report even if popup creation is blocked. Folder publication rewrites
the stored asset root to src/ and crop references to src/crops/.

The coordinator keeps at most128 ready native ROI Statistics captures keyed by
ROI, durable source order and loaded source ID/generation. Immutable Finding
validation still guards attachment; source-context reset clears the cache. Checked
Save requires feature=statistics and matching ROI/channel/source measurements for
all records, so another captured feature cannot satisfy the Statistics contract.
The footer report action opens existing non-symlink folder-mode index.html without
mutating notes or regenerating output; availability refreshes on Save/Open/reset
and dock display/click. It does not authorize historical metrics as live analysis.
Memo ROI navigation also remembers and backfills matching ready evidence after
canonical flush_pending_analysis: native cache hits do not emit analysis_settled.
This allows revisiting records whose bounded Memo evidence entry was evicted,
without new computation, source/cache mutation or a second completion producer.
