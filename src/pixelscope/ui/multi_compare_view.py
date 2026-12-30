from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass
from typing import Any, cast

from PySide6.QtCore import Signal
from PySide6.QtGui import QHideEvent, QShowEvent
from PySide6.QtWidgets import QGridLayout, QWidget

from pixelscope.core.image_document import ImageDocument
from pixelscope.core.line_profile import LineSelection
from pixelscope.core.roi import RoiBounds, roi_fits_shape
from pixelscope.ui.image_viewer import ImageViewer


@dataclass(frozen=True)
class MultiCompareViewState:
    """Display-only state retained while another workspace page is shown."""

    active_document_id: str | None
    ranges: tuple[tuple[float, float], tuple[float, float]] | None


@dataclass(frozen=True)
class _ReviewTileCheckpoint:
    """Only live display geometry/flags; no source payload or worker retained."""

    viewer: ImageViewer
    document: ImageDocument
    ranges: tuple[tuple[float, float], tuple[float, float]]
    physical_target: float | None
    screen_target: float | None
    last_zoom: float | None
    fit_mode: bool


@dataclass(frozen=True)
class _ReviewApplyCheckpoint:
    epoch: int
    tiles: tuple[_ReviewTileCheckpoint, ...]
    sync_enabled: bool
    active_viewer: ImageViewer | None


class MultiCompareView(QWidget):
    """Synchronized 2/4/6-slot viewer for one comparison page."""

    cursor_moved = Signal(object, int, int, object)
    roi_changed = Signal(object)
    roi_cleared = Signal()
    line_changed = Signal(object)
    line_cleared = Signal()
    active_document_changed = Signal(object)
    zoom_changed = Signal(float)
    focus_document_requested = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self.capacity = 0
        self._syncing_range = False
        self._setting_documents = False
        # Monotonic per-widget epoch: an old foreground completion has no
        # permission to replay a saved viewport after user input or shutdown.
        self._review_restore_epoch = 0
        self._review_restore_pending_epoch: int | None = None
        self._review_restore_applied_epoch: int | None = None
        self._review_restore_closed = False
        self._review_restoring = False
        self._review_apply_checkpoint: _ReviewApplyCheckpoint | None = None
        self._review_rollback_error: str | None = None
        self._layout_refit_active = False
        self._pending_initial_fit: tuple[tuple[str, int], ...] | None = None
        self._document_count = 0
        self._arranged_count = -1
        self._primary_controls_enabled = False
        self._active_viewer: ImageViewer | None = None
        self.sync_enabled = True
        self.layout_kind = "Auto"
        self.focus_document_id: str | None = None
        self.viewers = [ImageViewer(self) for _ in range(6)]
        self._presentation_viewers = list(self.viewers)
        self._presentation_document_ids: tuple[str, ...] = ()
        self._presentation_has_difference = False
        self._layout = QGridLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(3)
        for viewer in self.viewers:
            viewer.cursor_moved.connect(
                lambda x, y, value, active=viewer: self._on_cursor(active, x, y, value)
            )
            viewer.activated.connect(self.cancel_review_restore)
            viewer.activated.connect(self._cancel_pending_initial_fit)
            viewer.activated.connect(self._activate_viewer)
            viewer.view_box.user_navigation_started.connect(self.cancel_review_restore)
            viewer.view_box.user_navigation_started.connect(self._cancel_pending_initial_fit)
            viewer.focus_requested.connect(self._request_focus)
            viewer.zoom_changed.connect(self.zoom_changed)
            viewer.roi_changed.connect(self.roi_changed)
            viewer.roi_cleared.connect(self.roi_cleared)
            viewer.line_changed.connect(self.line_changed)
            viewer.line_cleared.connect(self.line_cleared)
            viewer.view_box.sigRangeChanged.connect(
                lambda _box, ranges, _changed=None, active=viewer: self._sync_range(active, ranges)
            )
        self.set_capacity(2)

    @property
    def visible_viewers(self) -> list[ImageViewer]:
        return self._presentation_viewers[: self.capacity]

    @property
    def occupied_viewers(self) -> list[ImageViewer]:
        return [
            viewer
            for viewer in self.visible_viewers
            if viewer.document is not None and not viewer.isHidden()
        ]

    def set_capacity(self, capacity: int) -> None:
        if capacity not in (2, 4, 6):
            raise ValueError("comparison capacity must be 2, 4, or 6")
        if capacity == self.capacity:
            return
        if not self._review_restoring:
            self.cancel_review_restore()
        shrinking_diff_presentation = capacity < self.capacity and self._presentation_has_difference
        self.capacity = capacity
        if shrinking_diff_presentation:
            # MainWindow immediately follows a Difference capacity change with
            # set_documents(). Deferring the hide step prevents a retained source
            # from briefly leaving the active set and releasing its gained preview.
            self._arranged_count = -1
            return
        self._arrange_viewers(min(self._document_count, capacity))

    def set_documents(
        self,
        documents: list[ImageDocument],
        start_index: int,
        total: int,
        roi: RoiBounds | None,
        line: LineSelection | None,
        preserve_view: bool = False,
        slot_by_id: dict[str, int] | None = None,
        fixed_geometry_count: int | None = None,
        local_slots: bool = False,
        pending_active_id: str | None = None,
    ) -> None:
        previous_active_id = (
            self._active_viewer.document.document_id
            if preserve_view
            and self._active_viewer is not None
            and self._active_viewer.document is not None
            else None
        )
        page = tuple((d.document_id, d.generation) for d in documents[: self.capacity])
        pending = any(d.loading_state in ("pending", "loading") for d in documents)
        if not preserve_view:
            self._pending_initial_fit = page if pending and self.sync_enabled else None
        elif self._pending_initial_fit != page:
            self._pending_initial_fit = None
        final_initial_fit = self._pending_initial_fit == page and not pending
        if final_initial_fit:
            self._pending_initial_fit = None
        requires_refit = not preserve_view or self._layout_refit_active or final_initial_fit
        self._layout_refit_active = requires_refit
        for viewer in self.viewers:
            if requires_refit:
                viewer.begin_layout_refit()
            else:
                viewer.end_layout_refit()
        anchor_range = (
            self._current_shared_range() if not requires_refit and self.sync_enabled else None
        )
        # A range alone encodes the old viewport dimensions. Re-measuring it
        # after rearranging tiles can silently replace the physical zoom.
        anchor = next(
            (
                v
                for v in self.visible_viewers
                if v.document is not None
                and v.document is v.presented_document
                and v.document.preview is not None
            ),
            None,
        )
        preserved_percent = (
            anchor.measure_physical_zoom().percent
            if anchor_range is not None and anchor is not None
            else None
        )
        document_versions = tuple((d.document_id, d.generation, id(d.source)) for d in documents)
        self._prepare_viewers_for_documents(documents)
        self._setting_documents = True
        self._document_count = min(len(documents), self.capacity)
        geometry_count = min(
            fixed_geometry_count if fixed_geometry_count is not None else self._document_count,
            self.capacity,
        )
        displayed_documents = documents[: self._document_count]
        # Every multi-image representation, including split-channel views,
        # exposes the same explicit Primary interaction. MainWindow owns the
        # semantic mapping for source comparisons versus derived channel views.
        self._primary_controls_enabled = self._document_count > 1
        displayed_ids = {document.document_id for document in displayed_documents}
        if self._primary_controls_enabled and self.focus_document_id not in displayed_ids:
            self.focus_document_id = displayed_documents[0].document_id
        elif not self._primary_controls_enabled:
            self.focus_document_id = None
        updates_were_enabled = self.updatesEnabled()
        if updates_were_enabled:
            self.setUpdatesEnabled(False)
        try:
            self._arrange_viewers(geometry_count)
            self._layout.activate()
            controls_realized = self.isVisible() or geometry_count in (3, 5)
            for slot, viewer in enumerate(self.visible_viewers):
                document = documents[slot] if slot < len(documents) else None
                role = ""
                if document is not None and document.channel_layout == "DIFFERENCE":
                    role = "Diff"
                logical_slot = (
                    slot_by_id.get(document.document_id, start_index + slot + 1)
                    if document is not None and slot_by_id is not None
                    else start_index + slot + 1
                )
                viewer.set_tile_context(logical_slot, role)
                viewer.set_focus(
                    document is not None and document.document_id == self.focus_document_id
                )
                viewer.set_focus_control_visible(
                    document is not None and self._primary_controls_enabled and controls_realized
                )
                newly_ready = (
                    document is not None
                    and document.preview is not None
                    and viewer.presented_document is not None
                    and viewer.presented_document.document_id == document.document_id
                    and viewer.document is not viewer.presented_document
                )
                viewer.set_document(
                    document, fit=not preserve_view or (newly_ready and not self.sync_enabled)
                )
                if document is None:
                    viewer.set_header("")
                else:
                    if role == "Diff":
                        position = "Diff"
                    elif local_slots:
                        position = str(logical_slot)
                    else:
                        position = f"{logical_slot}/{total}"
                    viewer.set_header(f"[{position}] {document.display_name}")
                viewer.set_roi_bounds(roi if viewer.document is document else None)
                viewer.set_line_selection(line if viewer.document is document else None)
        finally:
            if updates_were_enabled:
                self.setUpdatesEnabled(True)
            self._setting_documents = False
        if updates_were_enabled:
            self.update()
        ready = self._ready_viewers()
        active = next(
            (
                viewer
                for viewer in ready
                if viewer.document is not None and viewer.document.document_id == previous_active_id
            ),
            None,
        )
        # An unavailable but still-loading navigation anchor is not a reason
        # to select whichever other worker happens to finish first.
        if active is None and pending_active_id not in displayed_ids:
            active = next(iter(ready), None)
        if active is not None:
            self._activate_viewer(active)
        else:
            self._clear_active_viewer()
        if anchor_range is not None:
            if preserved_percent is None:
                self._apply_range(anchor_range)
            elif document_versions == tuple(
                (d.document_id, d.generation, id(d.source)) for d in documents
            ):
                center = tuple(sum(axis) / 2 for axis in anchor_range)
                was_syncing = self._syncing_range
                self._syncing_range = True
                try:
                    for viewer in self._ready_viewers():
                        viewer.set_physical_zoom(preserved_percent, (center[0], center[1]))
                finally:
                    self._syncing_range = was_syncing
        elif (
            requires_refit
            and documents
            and (final_initial_fit or all(document.preview is not None for document in documents))
        ):
            self.fit_images()
            self._finish_layout_refit()
        elif requires_refit and any(document.preview is not None for document in documents):
            # Keep ready tiles interactive. The separate initial-fit intent
            # is revoked by actual input, not by programmatic range changes.
            self._finish_layout_refit()
        elif not documents or all(
            document.loading_state not in ("pending", "loading") for document in documents
        ):
            self._finish_layout_refit()

    def _prepare_viewers_for_documents(self, documents: list[ImageDocument]) -> None:
        target_documents = documents[: self.capacity]
        target_ids = tuple(document.document_id for document in target_documents)
        target_has_difference = any(
            document.channel_layout == "DIFFERENCE" for document in target_documents
        )
        if target_ids == self._presentation_document_ids:
            return

        if target_has_difference != self._presentation_has_difference:
            self._reuse_viewers_for_documents(target_documents)
        else:
            self._set_presentation_viewers(list(self.viewers))
        self._presentation_document_ids = target_ids
        self._presentation_has_difference = target_has_difference

    def _set_presentation_viewers(self, viewers: list[ImageViewer]) -> None:
        previous_ids = tuple(id(viewer) for viewer in self._presentation_viewers)
        next_ids = tuple(id(viewer) for viewer in viewers)
        if next_ids == previous_ids:
            return
        self._presentation_viewers = viewers
        self._arranged_count = -1

    def _reuse_viewers_for_documents(self, documents: list[ImageDocument]) -> None:
        """Keep retained sources on their viewers while Difference membership changes."""

        by_document_id: dict[str, ImageViewer] = {}
        for viewer in self.viewers:
            presented = viewer.presented_document
            if presented is not None and presented.document_id not in by_document_id:
                by_document_id[presented.document_id] = viewer

        used_viewer_ids: set[int] = set()
        ordered: list[ImageViewer | None] = []
        for document in documents:
            reusable = by_document_id.get(document.document_id)
            if reusable is None or id(reusable) in used_viewer_ids:
                ordered.append(None)
                continue
            ordered.append(reusable)
            used_viewer_ids.add(id(reusable))

        remaining = [viewer for viewer in self.viewers if id(viewer) not in used_viewer_ids]
        filled: list[ImageViewer] = []
        for reusable in ordered:
            filled.append(remaining.pop(0) if reusable is None else reusable)
        self._set_presentation_viewers([*filled, *remaining])

    def set_shared_roi(self, bounds: RoiBounds | None) -> None:
        for viewer in self.visible_viewers:
            viewer.set_roi_bounds(bounds if viewer.document is viewer.presented_document else None)

    def publish_pending_document(
        self,
        document: ImageDocument,
        roi: RoiBounds | None,
        line: LineSelection | None,
        *,
        pending_active_id: str | None = None,
    ) -> bool:
        """Bind one completed foreground tile without rebuilding the page."""
        viewer = next(
            (
                candidate
                for candidate in self.visible_viewers
                if not candidate.isHidden()
                and candidate.presented_document is not None
                and candidate.presented_document.document_id == document.document_id
            ),
            None,
        )
        if viewer is None or (document.preview is None and document.loading_state != "error"):
            return False
        anchor = next(
            (
                candidate
                for candidate in self.occupied_viewers
                if candidate is not viewer and candidate.document is candidate.presented_document
            ),
            None,
        )
        was_syncing = self._syncing_range
        self._syncing_range = True
        try:
            viewer.set_document(document, fit=viewer.document is not viewer.presented_document)
            viewer.set_roi_bounds(
                roi
                if document.preview is not None
                and (roi is None or roi_fits_shape(document.reference_shape, roi))
                else None
            )
            viewer.set_line_selection(line if document.preview is not None else None)
            if document.preview is not None and self.sync_enabled and anchor is not None:
                percent = anchor.measure_physical_zoom().percent
                x_range, y_range = anchor.view_box.viewRange()
                if percent is not None:
                    viewer.set_physical_zoom(percent, (sum(x_range) / 2, sum(y_range) / 2))
            if self._layout_refit_active and document.preview is not None:
                self._finish_layout_refit()
        finally:
            self._syncing_range = was_syncing
        ready = self._ready_viewers()
        if self._active_viewer not in ready:
            # Pending anchor is supplied by MainWindow's current selection.
            # Ready tiles stay interactive; an explicit activation updates that
            # selection, and a failed/suppressed anchor permits normal fallback.
            anchor_pending = pending_active_id is not None and any(
                candidate.presented_document is not None
                and candidate.presented_document.document_id == pending_active_id
                for candidate in self.visible_viewers
                if not candidate.isHidden()
            )
            active = None
            if not anchor_pending:
                active = viewer if viewer in ready else (ready[0] if ready else None)
            if active is not None:
                self._activate_viewer(active)
            else:
                self._clear_active_viewer()
        self._sync_primary_control_visibility(self.isVisible())
        return True

    def refresh_document(self, document: ImageDocument) -> bool:
        """Upload a changed preview only to the tile currently displaying it."""

        viewer = next(
            (
                candidate
                for candidate in self.occupied_viewers
                if candidate.document is document
                or (
                    candidate.document is not None
                    and candidate.document.document_id == document.document_id
                )
            ),
            None,
        )
        if viewer is None:
            return False
        viewer.set_document(document, fit=False)
        viewer.set_header(document.display_name)
        return True

    def set_shared_line(self, selection: LineSelection | None) -> None:
        for viewer in self.visible_viewers:
            viewer.set_line_selection(
                selection if viewer.document is viewer.presented_document else None
            )

    def _cancel_pending_initial_fit(self, *_args: object) -> None:
        self._pending_initial_fit = None

    def _ready_viewers(self) -> list[ImageViewer]:
        return [
            viewer
            for viewer in self.occupied_viewers
            if viewer.document is viewer.presented_document
            and viewer.document is not None
            and viewer.document.preview is not None
        ]

    def fit_images(self) -> None:
        # set_documents() legitimately fits as a foreground load finishes.
        if not self._review_restoring and not self._layout_refit_active:
            self.cancel_review_restore()
        occupied = self._ready_viewers()
        if not occupied:
            return
        self._cancel_pending_initial_fit()
        self._syncing_range = True
        try:
            if not self.sync_enabled:
                for viewer in occupied:
                    viewer.fit_image()
            else:
                anchor = occupied[0]
                anchor.fit_image()
                self._apply_range(anchor.view_box.viewRange(), source=anchor)
        finally:
            self._syncing_range = False

    def zoom_100_percent(self) -> None:
        if not self._review_restoring:
            self.cancel_review_restore()
        occupied = self._ready_viewers()
        if not occupied:
            return
        self._cancel_pending_initial_fit()
        self._syncing_range = True
        try:
            if not self.sync_enabled:
                for viewer in occupied:
                    viewer.zoom_100_percent()
            else:
                anchor = occupied[0]
                anchor.zoom_100_percent()
                self._apply_range(anchor.view_box.viewRange(), source=anchor)
        finally:
            self._syncing_range = False

    def zoom_by(self, factor: float) -> None:
        self._cancel_pending_initial_fit()
        if not self._review_restoring:
            self.cancel_review_restore()
        ready = self._ready_viewers()
        anchor = self._active_viewer
        if anchor not in ready:
            anchor = ready[0] if ready else None
        if anchor is not None:
            anchor.zoom_by(factor)

    def clear_roi(self) -> None:
        for viewer in self.visible_viewers:
            viewer.set_roi_bounds(None)

    def clear_line(self) -> None:
        for viewer in self.visible_viewers:
            viewer.set_line_selection(None)

    def set_sync_enabled(self, enabled: bool) -> None:
        if enabled != self.sync_enabled and not self._review_restoring:
            self.cancel_review_restore()
        if enabled != self.sync_enabled:
            self._cancel_pending_initial_fit()
        self.sync_enabled = enabled

    def set_layout_kind(self, kind: str, focus_document_id: str | None = None) -> None:
        if (
            kind != self.layout_kind or focus_document_id != self.focus_document_id
        ) and not self._review_restoring:
            self.cancel_review_restore()
        self.layout_kind = kind
        self.focus_document_id = focus_document_id

    def begin_review_restore(self, epoch: int) -> bool:
        """Reserve a new owner-issued epoch after canonical workspace staging.

        W09, not this widget, waits for foreground/Display Gain completion.
        Retry the adapter with this epoch on terminal settle notifications.
        """
        if (
            self._review_restore_closed
            or not isinstance(epoch, int)
            or isinstance(epoch, bool)
            or epoch <= self._review_restore_epoch
        ):
            return False
        # A reentrant newer request revokes and unwinds the older apply
        # before it can stage another viewport. No old rollback may touch
        # the new epoch after this point.
        self.cancel_review_restore()
        self._review_restore_epoch = epoch
        self._review_restore_pending_epoch = epoch
        self._review_restore_applied_epoch = None
        self._review_rollback_error = None
        return True

    def _begin_review_apply(self, epoch: int) -> bool:
        """Snapshot every tile before the first synchronous W01 mutation."""
        if self._review_restore_pending_epoch != epoch or self._review_apply_checkpoint:
            return False
        tiles: list[_ReviewTileCheckpoint] = []
        for viewer in self.occupied_viewers:
            document = viewer.document
            if document is None or viewer._graphics_resources_disposed:
                return False
            ranges = viewer.view_box.viewRange()
            tiles.append(
                _ReviewTileCheckpoint(
                    viewer=viewer,
                    document=document,
                    ranges=(
                        (float(ranges[0][0]), float(ranges[0][1])),
                        (float(ranges[1][0]), float(ranges[1][1])),
                    ),
                    physical_target=viewer._physical_zoom_target,
                    screen_target=viewer._screen_recalibration_target,
                    last_zoom=viewer._last_valid_physical_zoom,
                    fit_mode=viewer._fit_mode,
                )
            )
        self._review_apply_checkpoint = _ReviewApplyCheckpoint(
            epoch, tuple(tiles), self.sync_enabled, self._active_viewer
        )
        self._review_rollback_error = None
        return True

    def _finish_review_apply(self, epoch: int) -> None:
        checkpoint = self._review_apply_checkpoint
        if checkpoint is not None and checkpoint.epoch == epoch:
            self._review_apply_checkpoint = None

    def cancel_review_restore(self, *_args: object) -> int:
        """Undo in-flight changes *before* a new user gesture takes authority.

        This slot runs synchronously at the start of mouse/wheel/focus actions.
        A later source replacement or deletion cannot be overwritten: in that
        case an explicit rollback error is exposed to the Review adapter.
        """
        checkpoint = self._review_apply_checkpoint
        self._review_apply_checkpoint = None
        self._review_restore_pending_epoch = None
        if checkpoint is not None:
            prior_syncing = self._syncing_range
            self._syncing_range = True
            errors: list[str] = []
            try:
                for tile in checkpoint.tiles:
                    viewer = tile.viewer
                    if viewer._graphics_resources_disposed or viewer.document is not tile.document:
                        errors.append("source-replaced-or-closed")
                        continue
                    try:
                        viewer.view_box.setRange(
                            xRange=tile.ranges[0], yRange=tile.ranges[1], padding=0
                        )
                        viewer._physical_zoom_target = tile.physical_target
                        viewer._screen_recalibration_target = tile.screen_target
                        viewer._last_valid_physical_zoom = tile.last_zoom
                        viewer._fit_mode = tile.fit_mode
                    except (RuntimeError, ValueError, TypeError) as exc:
                        errors.append(f"range-rollback-failed:{type(exc).__name__}")
                if not errors:
                    self.sync_enabled = checkpoint.sync_enabled
                    self._active_viewer = checkpoint.active_viewer
                    for viewer in self.viewers:
                        if not viewer._graphics_resources_disposed:
                            viewer.set_active(viewer is checkpoint.active_viewer)
            finally:
                self._syncing_range = prior_syncing
            if errors:
                self._review_rollback_error = ";".join(errors)
        return self._review_restore_epoch

    def capture_view_state(self) -> MultiCompareViewState:
        ranges = self._current_shared_range()
        active_document_id = (
            self._active_viewer.document.document_id
            if self._active_viewer is not None and self._active_viewer.document is not None
            else None
        )
        return MultiCompareViewState(
            active_document_id=active_document_id,
            ranges=(
                (float(ranges[0][0]), float(ranges[0][1])),
                (float(ranges[1][0]), float(ranges[1][1])),
            )
            if ranges is not None
            else None,
        )

    def restore_view_state(self, state: MultiCompareViewState) -> None:
        if state.ranges is not None:
            self._apply_range(state.ranges)
        if state.active_document_id is not None:
            active = next(
                (
                    viewer
                    for viewer in self.occupied_viewers
                    if viewer.document is not None
                    and viewer.document.document_id == state.active_document_id
                ),
                None,
            )
            if active is not None:
                self._activate_viewer(active)

    def enable_cursor(self, enabled: bool) -> None:
        for viewer in self.viewers:
            viewer.enable_cursor(enabled)

    def set_interaction_mode(self, mode: str) -> None:
        for viewer in self.viewers:
            viewer.set_interaction_mode(mode)

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        self._sync_primary_control_visibility(True)

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802
        self._sync_primary_control_visibility(False)
        super().hideEvent(event)

    def shutdown(self) -> None:
        """Deterministically release restore hooks and owned graphics resources."""
        if self._review_restore_closed:
            return
        self.cancel_review_restore()
        self._review_restore_closed = True
        for viewer in self.viewers:
            with suppress(RuntimeError, TypeError):
                viewer.activated.disconnect(self.cancel_review_restore)
            with suppress(RuntimeError, TypeError):
                viewer.activated.disconnect(self._cancel_pending_initial_fit)
            with suppress(RuntimeError, TypeError):
                viewer.view_box.user_navigation_started.disconnect(self.cancel_review_restore)
            with suppress(RuntimeError, TypeError):
                viewer.view_box.user_navigation_started.disconnect(self._cancel_pending_initial_fit)
            viewer.shutdown()

    def _sync_primary_control_visibility(self, workspace_visible: bool) -> None:
        for viewer in self.viewers:
            viewer.set_focus_control_visible(
                workspace_visible
                and self._primary_controls_enabled
                and viewer.document is not None
                and not viewer.isHidden()
            )

    def _on_cursor(self, viewer: ImageViewer, x: int, y: int, value: object) -> None:
        document = viewer.document
        if document is None or document is not viewer.presented_document:
            return
        for candidate in self._ready_viewers():
            candidate.show_cursor(x, y)
        self.cursor_moved.emit(document, x, y, value)

    def _sync_range(self, source: ImageViewer, ranges: Any) -> None:
        if self._syncing_range or self._setting_documents:
            return
        if source.document is None or source.document is not source.presented_document:
            return
        if self._layout_refit_active:
            return
        if not isinstance(ranges, list | tuple) or len(ranges) != 2:
            return
        self._syncing_range = True
        try:
            if self.sync_enabled:
                self._apply_range(ranges, source)
        finally:
            self._syncing_range = False

    def fit_roi(self, bounds: RoiBounds) -> None:
        """One owner transaction; fitting tiles must not replay range sync."""
        ready = self._ready_viewers()
        if ready:
            self._cancel_pending_initial_fit()
        was_syncing = self._syncing_range
        self._syncing_range = True
        try:
            for viewer in ready:
                viewer.fit_roi(bounds)
            if self.sync_enabled and ready:
                anchor = min(
                    ready,
                    key=lambda viewer: viewer.measure_physical_zoom().percent or float("inf"),
                )
                self._apply_range(anchor.view_box.viewRange(), anchor)
                # Edge clamping for a large tile can hide the ROI in a short
                # follower. Constrain the shared center to their intersection.
                half_width = min(
                    (v.view_box.viewRange()[0][1] - v.view_box.viewRange()[0][0]) / 2 for v in ready
                )
                half_height = min(
                    (v.view_box.viewRange()[1][1] - v.view_box.viewRange()[1][0]) / 2 for v in ready
                )
                x, y = anchor.view_box.viewRange()
                center_x = min(
                    max(sum(x) / 2, bounds.x + bounds.width - half_width), bounds.x + half_width
                )
                center_y = min(
                    max(sum(y) / 2, bounds.y + bounds.height - half_height), bounds.y + half_height
                )
                percent = anchor.measure_physical_zoom().percent
                if percent is not None:
                    anchor.set_physical_zoom(percent, (center_x, center_y))
                    self._apply_range(anchor.view_box.viewRange(), anchor)
        finally:
            self._syncing_range = was_syncing

    def _current_shared_range(self) -> list[list[float]] | None:
        for viewer in self.visible_viewers:
            if (
                viewer.document is not None
                and viewer.document is viewer.presented_document
                and viewer.document.preview is not None
            ):
                return cast(list[list[float]], viewer.view_box.viewRange())
        return None

    def _finish_layout_refit(self) -> None:
        self._layout_refit_active = False
        for viewer in self.viewers:
            viewer.end_layout_refit()

    def _apply_range(self, ranges: Any, source: ImageViewer | None = None) -> None:
        anchor = source or next(iter(self._ready_viewers()), None)
        if anchor is None:
            return
        was_syncing = self._syncing_range
        self._syncing_range = True
        try:
            if source is None:
                # A saved range is authoritative for the anchor too. Measure
                # its saved scale only after applying it, not from the view
                # that happens to be displayed when restoration starts.
                anchor.view_box.setRange(xRange=ranges[0], yRange=ranges[1], padding=0)
            # Each tile has its own effective viewport size; propagate the
            # reference center and measured physical scale rather than ranges.
            percent = anchor.measure_physical_zoom().percent
            if percent is None:
                return
            center_x = (float(ranges[0][0]) + float(ranges[0][1])) / 2.0
            center_y = (float(ranges[1][0]) + float(ranges[1][1])) / 2.0
            for viewer in self._ready_viewers():
                if source is None or viewer is not anchor:
                    viewer.set_physical_zoom(percent, (center_x, center_y))
        finally:
            self._syncing_range = was_syncing

    def _clear_active_viewer(self) -> None:
        self._active_viewer = None
        for candidate in self.viewers:
            candidate.set_active(False)

    def _activate_viewer(self, viewer: object) -> None:
        if (
            not isinstance(viewer, ImageViewer)
            or viewer.document is None
            or viewer.document is not viewer.presented_document
        ):
            return
        self._active_viewer = viewer
        for candidate in self.viewers:
            candidate.set_active(candidate is viewer)
        self.active_document_changed.emit(viewer.document)

    def _request_focus(self, viewer: object) -> None:
        if (
            isinstance(viewer, ImageViewer)
            and viewer.document is not None
            and viewer.document is viewer.presented_document
        ):
            self.cancel_review_restore()
            self.focus_document_requested.emit(viewer.document)

    def _arrange_viewers(self, count: int) -> None:
        if count == self._arranged_count:
            return
        self._arranged_count = count
        for viewer in self.viewers:
            self._layout.removeWidget(viewer)
        if count <= 0:
            for viewer in self.viewers:
                viewer.hide()
            return

        active = self.visible_viewers[:count]
        active_ids = {id(viewer) for viewer in active}
        for viewer in self.viewers:
            if id(viewer) not in active_ids and not viewer.isHidden():
                viewer.hide()

        placements, row_stretches, column_stretches = self._fixed_geometry(count)
        for viewer, (row, column, row_span, column_span) in zip(active, placements, strict=False):
            self._layout.addWidget(viewer, row, column, row_span, column_span)
            if viewer.isHidden():
                viewer.show()
        for row in range(3):
            self._layout.setRowStretch(row, row_stretches[row] if row < len(row_stretches) else 0)
        for column in range(3):
            self._layout.setColumnStretch(
                column,
                column_stretches[column] if column < len(column_stretches) else 0,
            )

    @staticmethod
    def _fixed_geometry(
        count: int,
    ) -> tuple[
        tuple[tuple[int, int, int, int], ...],
        tuple[int, ...],
        tuple[int, ...],
    ]:
        if count == 1:
            return ((0, 0, 1, 1),), (1,), (1,)
        if count == 2:
            return ((0, 0, 1, 1), (0, 1, 1, 1)), (1,), (1, 1)
        if count == 3:
            return (
                ((0, 0, 2, 1), (0, 1, 1, 1), (1, 1, 1, 1)),
                (1, 1),
                (1, 1),
            )
        if count == 4:
            return (
                tuple((index // 2, index % 2, 1, 1) for index in range(4)),
                (1, 1),
                (1, 1),
            )
        if count == 5:
            return (
                (
                    (0, 0, 2, 1),
                    (0, 1, 1, 1),
                    (1, 1, 1, 1),
                    (2, 0, 1, 1),
                    (2, 1, 1, 1),
                ),
                (1, 1, 1),
                (1, 1),
            )
        return (
            tuple((index // 2, index % 2, 1, 1) for index in range(6)),
            (1, 1, 1),
            (1, 1),
        )
