"""Contextual video presentation panel using the existing image viewport."""

from __future__ import annotations

from pathlib import Path
from time import monotonic
from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from pixelscope.app.video_playback_controller import VideoPlaybackController, VideoRequest
from pixelscope.core.image_document import ImageDocument
from pixelscope.core.roi import RoiBounds, roi_fits_shape
from pixelscope.io.video_playback_session import VideoPresentation
from pixelscope.ui.image_viewer import ImageViewer


class VideoPlaybackPanel(QWidget):
    """Private viewport adapters; only the committed pair is presentation authority."""

    drained = Signal()
    return_to_images = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("videoPlaybackPanel")
        self.controller = VideoPlaybackController()
        self._paths: tuple[Path, ...] = ()
        self._epoch = 0
        self._committed: VideoPresentation | None = None
        self._roi: RoiBounds | None = None
        self._playing = False
        self._syncing = False
        self._closing = False
        self._play_started = 0.0
        self._play_origin = 0
        self._play_fps = 24.0
        self._requested = 0
        self._slider_dragging = False
        self.viewers = [ImageViewer(self, video_frames=True) for _ in range(2)]
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        tiles = QHBoxLayout()
        for i, viewer in enumerate(self.viewers):
            viewer.set_tile_context(i + 1, "A" if i == 0 else "B")
            viewer.set_focus_control_visible(False)
            viewer.roi_changed.connect(self._set_roi)
            viewer.roi_cleared.connect(self.clear_roi)
            viewer.view_box.sigRangeChanged.connect(
                lambda _box, ranges, _changed=None, source=viewer: self._sync_range(source, ranges)
            )
            tiles.addWidget(viewer, 1)
        layout.addLayout(tiles, 1)
        controls = QHBoxLayout()
        self.play_button = QPushButton("Play")
        self.prev_button = QPushButton("−1")
        self.next_button = QPushButton("+1")
        self.fit_button = QPushButton("Fit")
        self.zoom_button = QPushButton("100%")
        self.return_button = QPushButton("Return to images")
        self.return_button.hide()
        self.frame_spin = QSpinBox()
        self.frame_spin.setRange(0, 2_147_483_647)
        self.frame_spin.setPrefix("Frame ")
        self.frame_spin.setKeyboardTracking(False)
        self.offset_spin = QSpinBox()
        self.offset_spin.setRange(-1_000_000, 1_000_000)
        self.offset_spin.setPrefix("B offset ")
        self.offset_spin.setKeyboardTracking(False)
        self.confirm = QCheckBox("Same sequence (index sync)")
        self.sync = QCheckBox("Sync zoom")
        self.sync.setChecked(True)
        for control in (
            self.play_button,
            self.prev_button,
            self.next_button,
            self.frame_spin,
            self.fit_button,
            self.zoom_button,
            self.return_button,
        ):
            controls.addWidget(control)
        layout.addLayout(controls)
        pair_controls = QHBoxLayout()
        for control in (self.offset_spin, self.confirm, self.sync):
            pair_controls.addWidget(control)
        pair_controls.addStretch()
        layout.addLayout(pair_controls)
        self.timeline = QSlider(Qt.Orientation.Horizontal)
        self.timeline.setRange(0, 0)
        self.timeline.setTracking(False)
        layout.addWidget(self.timeline)
        self.status = QLabel("Select video files")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.return_button.clicked.connect(self.return_to_images)  # type: ignore[attr-defined]
        self.play_button.clicked.connect(self.toggle_play)  # type: ignore[attr-defined]
        self.prev_button.clicked.connect(lambda: self.seek(max(0, self._requested - 1)))  # type: ignore[attr-defined]
        self.next_button.clicked.connect(lambda: self.seek(self._requested + 1))  # type: ignore[attr-defined]
        self.frame_spin.valueChanged.connect(self.seek)  # type: ignore[attr-defined]
        self.timeline.sliderPressed.connect(self._slider_pressed)  # type: ignore[attr-defined]
        self.timeline.sliderReleased.connect(self._slider_released)  # type: ignore[attr-defined]
        self.timeline.valueChanged.connect(self._timeline_changed)  # type: ignore[attr-defined]
        self.offset_spin.valueChanged.connect(self._offset_changed)  # type: ignore[attr-defined]
        self.confirm.toggled.connect(self._confirmation_changed)  # type: ignore[attr-defined]
        self.fit_button.clicked.connect(self.fit)  # type: ignore[attr-defined]
        self.zoom_button.clicked.connect(self.zoom_100)  # type: ignore[attr-defined]
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(5)
        self._timer.timeout.connect(self._poll)  # type: ignore[attr-defined]
        self._update_controls()

    @property
    def presentation(self) -> VideoPresentation | None:
        return self._committed

    def open_paths(self, paths: tuple[Path, ...]) -> None:
        if self._closing or not 1 <= len(paths) <= 2:
            raise ValueError("Select one or two video files")
        self.pause()
        self._epoch += 1
        self._paths = paths
        self._timer.start()
        self._committed = None
        self._roi = None
        self._set_value(self.offset_spin, 0)
        previous = self.timeline.blockSignals(True)
        try:
            self.timeline.setRange(0, 0)
        finally:
            self.timeline.blockSignals(previous)
        self.confirm.setChecked(False)
        for i, viewer in enumerate(self.viewers):
            viewer.set_document(None)
            viewer.setVisible(i < len(paths))
        self.seek(0)
        self._update_controls()

    @staticmethod
    def _set_value(widget: QSpinBox | QSlider, value: int) -> None:
        previous = widget.blockSignals(True)
        try:
            widget.setValue(value)
        finally:
            widget.blockSignals(previous)

    def _slider_pressed(self) -> None:
        self._slider_dragging = True
        self.pause()

    def _slider_released(self) -> None:
        self._slider_dragging = False
        self.seek(self.timeline.sliderPosition())

    def _timeline_changed(self, index: int) -> None:
        if not self._slider_dragging and (index != self._requested or not self.controller.busy):
            self.seek(index)

    def seek(self, index: int) -> None:
        self.pause()
        self._submit(index, verify=True)

    def _submit(self, index: int, *, verify: bool) -> None:
        if not self._paths or self._closing:
            return
        offset = self.offset_spin.value() if len(self._paths) == 2 else 0
        self._requested = max(0, -offset, min(index, 2_147_483_647))
        self._set_value(self.frame_spin, self._requested)
        self._set_value(self.timeline, self._requested)
        current = self._committed
        last = (
            " · showing " + " / ".join(f"{'AB'[i]} {f.index}" for i, f in enumerate(current.frames))
            if current is not None
            else ""
        )
        self.status.setText(f"Preparing frame {self._requested}{last} (decoded index)")
        self.controller.request(
            VideoRequest(self._epoch, self._paths, self._requested, offset, verify)
        )
        self._timer.start()
        self._update_controls()

    def _offset_changed(self, _value: int) -> None:
        self.seek(self._requested)

    def _confirmation_changed(self, checked: bool) -> None:
        was_playing = self._playing
        if not checked:
            self.pause()
        if self._committed is not None and (
            was_playing or self._requested == self._committed.reference_index
        ):
            self._describe_presentation(self._committed)
            if was_playing and not checked:
                self.seek(self._committed.reference_index)
        self._update_controls()

    def toggle_play(self) -> None:
        if self._playing:
            self.pause()
            if self._committed is not None:
                self.seek(self._committed.reference_index)
            self._update_controls()
            return
        if (
            self._committed is None
            or self.controller.busy
            or (len(self._paths) == 2 and not self.confirm.isChecked())
        ):
            return
        fps = self._committed.metadata[0].reported_fps or 24.0
        self._play_fps = min(60.0, max(1.0, fps))
        self._play_origin = self._committed.reference_index
        request = VideoRequest(
            self._epoch,
            self._paths,
            self._play_origin + 1,
            self._committed.offset,
            False,
        )
        if not self.controller.start_playback(request):
            return
        self._playing = True
        self._play_started = monotonic()
        self._timer.start()
        self.play_button.setText("Pause")

    def pause(self) -> None:
        self._playing = False
        self.controller.stop_playback()
        self.play_button.setText("Play")

    def _update_controls(self) -> None:
        active = bool(self._paths) and not self._closing
        pair = len(self._paths) == 2
        self.confirm.setVisible(pair)
        self.offset_spin.setVisible(pair)
        self.sync.setVisible(pair)
        for button in (self.prev_button, self.next_button, self.frame_spin, self.offset_spin):
            button.setEnabled(active)
        self.play_button.setEnabled(
            active
            and self._committed is not None
            and (not pair or self.confirm.isChecked())
            and (self._playing or not self.controller.busy)
        )

    def _poll(self) -> None:
        outcome = self.controller.poll()
        if self._playing:
            due = self._play_origin + int((monotonic() - self._play_started) * self._play_fps)
            outcome = self.controller.poll_playback(due)
        if self._closing:
            if self.controller.closed:
                self._timer.stop()
                for viewer in self.viewers:
                    viewer.shutdown()
                self.drained.emit()
            return
        if not self._paths and not self.controller.busy:
            self._timer.stop()
        if outcome is not None:
            if outcome.presentation is None:
                was_playing = self._playing
                self.pause()
                if was_playing and outcome.error == "FrameUnavailableError" and self._committed:
                    self._describe_presentation(self._committed)
                    self.status.setText(
                        self.status.text() + " · next requested frame unavailable; stopped"
                    )
                    self._update_controls()
                    if not self.controller.busy:
                        self._timer.stop()
                    return
                # No stale image can masquerade as the requested frame.
                self._committed = None
                for viewer in self.viewers:
                    viewer.set_document(None)
                if outcome.error == "VideoSourceChangedError":
                    self.confirm.setChecked(False)
                    self._roi = None
                    self.status.setText("Video source changed; reselect the files.")
                else:
                    self.status.setText(
                        f"Frame {outcome.request.index} unavailable ({outcome.error})"
                    )
            else:
                self._publish(outcome.presentation)
            self._update_controls()
        elif not self._playing and not self.controller.busy:
            self._update_controls()
        if not self._playing and not self.controller.busy:
            self._timer.stop()

    def _publish(self, presentation: VideoPresentation) -> None:
        self._syncing = True
        geometry_changed = self._committed is None
        try:
            for i, frame in enumerate(presentation.frames):
                rgb = frame.payload.rgb
                document = ImageDocument.from_array(
                    rgb,
                    self._paths[i].name,
                    channel_layout="RGB",
                    bit_depth=8,
                    prepared_preview=rgb,
                )
                previous_document = self.viewers[i].document
                geometry_changed |= (
                    previous_document is None
                    or previous_document.reference_shape != document.reference_shape
                )
                self.viewers[i].publish_video_frame(document)
            self._committed = presentation
            if geometry_changed:
                self._set_roi(self._roi)
        finally:
            self._syncing = False
        index = presentation.reference_index
        self._requested = index
        estimated = presentation.metadata[0].reported_frame_count
        maximum = max(index, min(2_147_483_647, (estimated or 1) - 1))
        previous = self.timeline.blockSignals(True)
        try:
            self.timeline.setMaximum(maximum)
            if not self._slider_dragging:
                self.timeline.setValue(index)
        finally:
            self.timeline.blockSignals(previous)
        self._set_value(self.frame_spin, index)
        self._describe_presentation(presentation)

    def _describe_presentation(self, presentation: VideoPresentation) -> None:
        estimated = presentation.metadata[0].reported_frame_count
        pair_text = " · ".join(
            f"{'AB'[i]} frame {f.index}" for i, f in enumerate(presentation.frames)
        )
        count_text = f" · estimated {estimated} frames" if estimated else ""
        alignment = (
            "index sync"
            if len(self._paths) == 2 and self.confirm.isChecked()
            else "decoded ordinal"
        )
        guidance = (
            " · Confirm same sequence to play A/B"
            if len(self._paths) == 2 and not self.confirm.isChecked()
            else ""
        )
        self.status.setText(
            f"{pair_text}{count_text} · RGB8 · {alignment}, no verified PTS{guidance}"
        )

    def _set_roi(self, bounds: object) -> None:
        roi = bounds if isinstance(bounds, RoiBounds) else None
        ready = [v for v in self.viewers[: len(self._paths)] if v.document is not None]
        if roi is not None and not all(
            roi_fits_shape(v.document.reference_shape, roi) for v in ready if v.document is not None
        ):
            roi = None
        self._roi = roi
        for viewer in self.viewers:
            viewer.set_roi_bounds(roi)

    def clear_roi(self) -> None:
        self._set_roi(None)

    def _sync_range(self, source: ImageViewer, _ranges: Any) -> None:
        if self._syncing or not self.sync.isChecked() or len(self._paths) != 2:
            return
        target = self.viewers[1] if source is self.viewers[0] else self.viewers[0]
        if source.document is None or target.document is None:
            return
        if source.document.reference_shape != target.document.reference_shape:
            return
        percent = source.zoom_percent
        if percent is None:
            return
        x, y = source.view_box.viewRange()
        self._syncing = True
        try:
            target.set_physical_zoom(percent, ((x[0] + x[1]) / 2, (y[0] + y[1]) / 2))
        finally:
            self._syncing = False

    def fit(self) -> None:
        for viewer in self.viewers[: len(self._paths)]:
            viewer.fit_image()

    def zoom_100(self) -> None:
        for viewer in self.viewers[: len(self._paths)]:
            viewer.zoom_100_percent()

    def deactivate(self) -> None:
        self.pause()
        self._paths = ()
        self._epoch += 1
        self._committed = None
        self._roi = None
        self.controller.release()
        self._timer.start()
        for viewer in self.viewers:
            viewer.set_document(None)
        self._update_controls()

    def shutdown(self) -> bool:
        """Return whether physical decoder drain and viewport disposal finished."""
        if not self._closing:
            self.deactivate()
            self._closing = True
            self.controller.close()
        return self.controller.closed
