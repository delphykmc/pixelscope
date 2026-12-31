"""Independent native-rendered video window, not an image workspace."""

from __future__ import annotations

import os
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from html import escape
from pathlib import PureWindowsPath
from threading import Event
from time import perf_counter

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QColor, QPaintEvent, QPalette, QResizeEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from pixelscope.video import Command, State, VideoError, load_runtime
from pixelscope.video.diagnostics import inspect_rejected_sources
from pixelscope.video.playback import Playback
from pixelscope.video.runtime import Runtime
from pixelscope.video.session import alignment_starts

_RUNTIME_ENV = "PIXELSCOPE_VIDEO_RUNTIME_DIR"
_ARCHIVE_ENV = "PIXELSCOPE_FFMPEG_ARCHIVE"
_SEEK_PROGRESS_DELAY_S = 0.25
_SOURCE_HINT = (
    "One source: Full clip (up to 600 s / 18,000 frames), HDR-to-SDR preview. "
    "For 2–4 phone videos use Phone comparison; otherwise set a positive SDR Range."
)


def _timed_runtime_load(
    loader: Callable[[str, str], Runtime], directory: str, archive: str
) -> tuple[Runtime, float]:
    started = perf_counter()
    runtime = loader(directory, archive)
    return runtime, (perf_counter() - started) * 1000


class _Surface(QWidget):
    """One native child HWND per session; only DXGI draws its content."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)

    def paintEvent(self, event: QPaintEvent) -> None:
        pass


class _Viewport(QWidget):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Window, QColor("#151515"))
        self.setPalette(palette)
        self.setAutoFillBackground(True)
        self.surface = _Surface(self)
        self.surface.hide()
        self._aspect = 16 / 9

    def retire_surface(self) -> None:
        # Only after native destroy, or before any session was created.
        self.surface.hide()
        self.surface.deleteLater()
        self.surface = _Surface(self)
        self.surface.hide()
        self._aspect = 16 / 9
        self.fit()

    def set_aspect(self, aspect: float) -> None:
        if aspect != self._aspect:
            self._aspect = aspect
            self.fit()

    def fit(self) -> None:
        width, height = self.width(), self.height()
        if width < 1 or height < 1:
            return
        w = min(width, max(1, round(height * self._aspect)))
        h = min(height, max(1, round(w / self._aspect)))
        self.surface.setGeometry((width - w) // 2, (height - h) // 2, w, h)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.fit()


class VideoViewer(QMainWindow):
    """One window, one live Playback; runtime preparation is a plain worker."""

    closed = Signal()

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        runtime_loader: Callable[[str, str], Runtime] = load_runtime,
    ) -> None:
        super().__init__(parent, Qt.WindowType.Window)
        self.setWindowTitle("PixelScope — Video Viewer")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(1200, 750)
        self._loader = runtime_loader
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="video-runtime")
        self._future: Future[tuple[Runtime, float]] | None = None
        self._prefetch: Future[tuple[Runtime, float]] | None = None
        self._runtime_key: tuple[str, str] | None = None
        self._dialog_active = False
        self._diagnostic_future: Future[str] | None = None
        self._diagnostic_detail = ""
        self._diagnostic_cancel = Event()
        self._archive = ""
        self._runtime: Runtime | None = None
        self._runtime_started = 0.0
        self._runtime_ms: float | None = None
        self._runtime_wait_started = 0.0
        self._runtime_wait_ms: float | None = None
        self._playback: Playback | None = None
        self._paths: tuple[str, ...] = ()
        self._seconds = 0
        self._phone_comparison = False
        self._frame_offsets: tuple[int, ...] | None = None
        self._fast_preview = False
        self._local_proof = False
        self._hwnd = 0
        self._fatal_runtime = False
        self._cancel_load = False
        self._window_close = False
        self._closed = False
        self._error: str | None = None
        self._seek_progress_since: float | None = None

        central = QWidget(self)
        layout = QVBoxLayout(central)
        toolbar = QHBoxLayout()
        self.open_button = QPushButton("Open videos…")
        self.open_button.clicked.connect(self.choose_videos)  # type: ignore[attr-defined]
        toolbar.addWidget(self.open_button)
        toolbar.addWidget(QLabel("Range (s)"))
        self.prefix = QSpinBox()
        self.prefix.setRange(0, 600)
        self.prefix.setSpecialValueText("Full clip")
        self.prefix.setValue(0)
        toolbar.addWidget(self.prefix)
        self.manual_alignment = QCheckBox("Manual frame alignment")
        self.manual_alignment.setToolTip("Set source offsets before opening 2–4 SDR videos")
        toolbar.addWidget(self.manual_alignment)
        self.phone_compare = QCheckBox("Phone comparison")
        self.phone_compare.setToolTip(
            "Compare 2–4 sources by frame ordinal; shortest source ends playback. "
            "Range is a nominal frame budget; HDR is shown as an SDR preview."
        )
        toolbar.addWidget(self.phone_compare)
        self.fast_seek = QCheckBox("Fast seek")
        self.fast_seek.setToolTip(
            "Local frame proof for a single Full clip or Phone comparison (2–4 sources). "
            "Play need not wait for the full index; unsupported sources use exact verification."
        )
        toolbar.addWidget(self.fast_seek)
        self.close_button = QPushButton("Close videos")
        self.close_button.clicked.connect(self.close_videos)  # type: ignore[attr-defined]
        toolbar.addWidget(self.close_button)
        toolbar.addStretch()
        layout.addLayout(toolbar)

        self.sources = QLabel(_SOURCE_HINT)
        self.sources.setTextFormat(Qt.TextFormat.PlainText)
        self.sources.setWordWrap(True)
        layout.addWidget(self.sources)
        self.viewport = _Viewport(central)
        layout.addWidget(self.viewport, 1)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        progress_policy = self.progress.sizePolicy()
        progress_policy.setHorizontalPolicy(QSizePolicy.Policy.Ignored)
        progress_policy.setRetainSizeWhenHidden(True)
        self.progress.setSizePolicy(progress_policy)
        self.progress.setFixedHeight(self.progress.sizeHint().height())
        self.progress.hide()
        layout.addWidget(self.progress)
        self.timeline = QSlider(Qt.Orientation.Horizontal)
        self.timeline.setRange(0, 0)
        self.timeline.setTracking(False)
        self.timeline.valueChanged.connect(self._seek_from_slider)  # type: ignore[attr-defined]
        layout.addWidget(self.timeline)

        controls = QHBoxLayout()
        self.play_button = QPushButton("Play")
        self.play_button.clicked.connect(self._play_or_pause)  # type: ignore[attr-defined]
        controls.addWidget(self.play_button)
        self.stop_button = QPushButton("Stop")
        self.stop_button.clicked.connect(self._stop)  # type: ignore[attr-defined]
        controls.addWidget(self.stop_button)
        self.previous_button = QPushButton("Previous frame")
        self.previous_button.clicked.connect(self._previous)  # type: ignore[attr-defined]
        controls.addWidget(self.previous_button)
        self.next_button = QPushButton("Next frame")
        self.next_button.clicked.connect(self._next)  # type: ignore[attr-defined]
        controls.addWidget(self.next_button)
        self.position = QLabel("Frame —")
        self.position.setTextFormat(Qt.TextFormat.PlainText)
        self.position.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        controls.addWidget(self.position, 1)
        layout.addLayout(controls)
        self.status = QLabel("Ready to open videos (native GPU rendering).")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.status.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.status.setFixedHeight(2 * self.status.fontMetrics().lineSpacing() + 4)
        self.status.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        layout.addWidget(self.status)
        self.setCentralWidget(central)

        self._timer = QTimer(self)
        self._timer.setInterval(15)
        self._timer.timeout.connect(self._tick)  # type: ignore[attr-defined]
        self.phone_compare.toggled.connect(self._refresh)  # type: ignore[attr-defined]
        self.prefix.valueChanged.connect(self._refresh)  # type: ignore[attr-defined]
        self._refresh()

    def _begin_runtime_load(self, directory: str, archive: str) -> Future[tuple[Runtime, float]]:
        self._runtime_key = (directory, archive)
        self._runtime_started = perf_counter()
        # The worker captures only a plain callable and immutable paths, no QWidget.
        return self._executor.submit(_timed_runtime_load, self._loader, directory, archive)

    def choose_videos(self) -> None:
        if (
            self._window_close
            or self._dialog_active
            or self._fatal_runtime
            or self._playback is not None
            or self._future is not None
            or self._diagnostic_future is not None
        ):
            return
        directory, archive = os.environ.get(_RUNTIME_ENV), os.environ.get(_ARCHIVE_ENV)
        self._dialog_active = True
        paths: list[str] = []
        offsets = None
        try:
            if self._runtime is None and self._prefetch is None and directory and archive:
                # Start before the chooser. No session, HWND, timer or visible busy state.
                # Cancellation of either dialog leaves this future available for reuse.
                self._prefetch = self._begin_runtime_load(directory, archive)
            paths, _ = QFileDialog.getOpenFileNames(
                self, "Open videos (1–4)", "", "Video files (*.mp4 *.mov *.mkv);;All files (*)"
            )
            if (
                paths
                and not self._window_close
                and self.manual_alignment.isChecked()
                and not self.phone_compare.isChecked()
                and len(paths) > 1
                and self.prefix.value() > 0
            ):
                offsets = self._choose_offsets(tuple(paths))
                if offsets is None:
                    paths = []
        finally:
            self._dialog_active = False
            if self._window_close:
                self.close()
        if paths and not self._window_close:
            self.open_paths(tuple(paths), self.prefix.value(), offsets)

    def _choose_offsets(self, paths: tuple[str, ...]) -> tuple[int, ...] | None:
        dialog = QDialog(self)
        dialog.setWindowTitle("Align video sources")
        layout = QVBoxLayout(dialog)
        info = QLabel(
            "Source 1 is the reference (0). Positive means use a later frame of that source. "
            "Maximum offset span: 300 frames. The common range may shorten."
        )
        info.setWordWrap(True)
        layout.addWidget(info)
        form = QFormLayout()
        spins = []
        for i, path in enumerate(paths):
            spin = QSpinBox()
            spin.setRange(-300, 300)
            spin.setEnabled(i != 0)
            label = QLabel(f"{i + 1}: {PureWindowsPath(path).name}")
            label.setTextFormat(Qt.TextFormat.PlainText)
            form.addRow(label, spin)
            spins.append(spin)
        layout.addLayout(form)
        error = QLabel("")
        layout.addWidget(error)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        layout.addWidget(buttons)
        buttons.rejected.connect(dialog.reject)  # type: ignore[attr-defined]

        def accept() -> None:
            try:
                alignment_starts(tuple(spin.value() for spin in spins), len(paths))
            except ValueError as exc:
                error.setText(str(exc))
                return
            dialog.accept()

        buttons.accepted.connect(accept)  # type: ignore[attr-defined]
        try:
            result = dialog.exec()
            return (
                tuple(spin.value() for spin in spins)
                if result == QDialog.DialogCode.Accepted
                else None
            )
        finally:
            buttons.accepted.disconnect(accept)  # type: ignore[attr-defined]
            dialog.deleteLater()

    def open_paths(
        self, paths: tuple[str, ...], seconds: int, frame_offsets: tuple[int, ...] | None = None
    ) -> None:
        if (
            self._window_close
            or self._dialog_active
            or self._fatal_runtime
            or self._future is not None
            or self._playback is not None
            or self._diagnostic_future is not None
        ):
            return
        compare = (
            len(paths) > 1
            and frame_offsets is None
            and (seconds == 0 or self.phone_compare.isChecked())
        )
        if (
            not 1 <= len(paths) <= 4
            or not 0 <= seconds <= 600
            or (seconds == 0 and len(paths) != 1 and not compare)
        ):
            self._error = "Choose 1–4 videos and a Range of 0–600 seconds."
            self._refresh()
            return
        if frame_offsets is not None:
            try:
                alignment_starts(frame_offsets, len(paths))
                if seconds == 0:
                    raise ValueError("Alignment requires a positive Range")
            except ValueError as exc:
                self._error = str(exc)
                self._refresh()
                return
        directory, archive = os.environ.get(_RUNTIME_ENV), os.environ.get(_ARCHIVE_ENV)
        if not directory or not archive:
            self._error = f"Configure {_RUNTIME_ENV} and {_ARCHIVE_ENV} before starting PixelScope."
            self._refresh()
            return
        if self._runtime_key is not None and self._runtime_key != (directory, archive):
            self._error = "RUNTIME_IDENTITY_CONFLICT: restart PixelScope to change runtime paths."
            self._refresh()
            return
        self._error = None
        self._diagnostic_detail = ""
        self._diagnostic_cancel = Event()
        self._archive = archive
        self._paths, self._seconds = paths, seconds
        self._frame_offsets = frame_offsets
        self._phone_comparison = compare
        self._fast_preview = False
        self._local_proof = self.fast_seek.isChecked() and (
            compare or (seconds == 0 and len(paths) == 1)
        )
        if len(paths) == 1:
            scope = "Full clip" if seconds == 0 else f"First {seconds} s"
            self.sources.setText(
                f"{PureWindowsPath(paths[0]).name} • {scope} • HDR shown as SDR preview"
            )
        else:
            locations = (
                ("Left", "Right")
                if len(paths) == 2
                else ("Top left", "Top right", "Bottom left", "Bottom right")
            )
            order = " | ".join(
                f"{location}: {PureWindowsPath(path).name}"
                for location, path in zip(locations[: len(paths)], paths, strict=True)
            )
            if compare:
                scope = "Common full range" if seconds == 0 else f"Up to {seconds} s nominal"
                self.sources.setText(
                    f"{scope} · frame ordinal comparison (not time aligned) · "
                    f"HDR SDR preview\n{order}"
                )
            elif frame_offsets is None:
                self.sources.setText(
                    f"First {seconds} s • Each source starts at its first frame "
                    f"(no content alignment)\n{order}"
                )
            else:
                self.sources.setText(
                    f"Manual alignment • up to {seconds} s • offsets {frame_offsets}\n{order}"
                )
        self.sources.setToolTip("<qt>" + "<br>".join(escape(path) for path in paths) + "</qt>")
        self._cancel_load = False
        self._runtime_ms = None
        self._runtime_wait_ms = 0.0
        if self._runtime is None:
            self._runtime_wait_started = perf_counter()
            if self._prefetch is not None:
                self._future, self._prefetch = self._prefetch, None
            else:
                self._future = self._begin_runtime_load(directory, archive)
            if not self._future.done():
                self._runtime_wait_ms = None
        else:
            self._start_session()
        if not (self._playback and self._playback.faulted) and not self._fatal_runtime:
            self._timer.start()
        self._refresh()

    def _start_session(self) -> None:
        runtime = self._runtime
        if runtime is None or self._window_close or self._cancel_load:
            return
        # Establish the native child after the top-level is visible.
        self.viewport.surface.show()
        self.viewport.fit()
        self._hwnd = int(self.viewport.surface.winId())
        try:
            playback = Playback(runtime.create_session(), prime_first_frame=True)
        except VideoError as exc:
            self._error = exc.code
            if exc.code.startswith("NATIVE_CALL_"):
                self._fatal_runtime = True
            self.viewport.retire_surface()
            self._hwnd = 0
            return
        self._playback = playback
        playback.open(
            self._paths,
            self._seconds,
            self._hwnd,
            self._frame_offsets,
            fast_preview=self._fast_preview,
            **({"local_proof": True} if self._local_proof else {}),
            **({"phone_compare": True} if self._phone_comparison else {}),
        )
        if playback.closing or playback.faulted:
            self.viewport.surface.hide()
        if playback.faulted:
            self._error = playback.error
            self._timer.stop()

    def close_videos(self) -> None:
        self._cancel_load = True
        if self._future is not None:
            self._future.cancel()
        if self._diagnostic_future is not None:
            self._diagnostic_cancel.set()
            self._diagnostic_future.cancel()
        if self._playback is not None:
            self._playback.close()
            self.viewport.surface.hide()
            if self._playback.faulted:
                self._error = self._playback.error
                self._timer.stop()
        self._refresh()

    def _tick(self) -> None:
        future = self._future
        if future is not None and future.done():
            self._future = None
            if not future.cancelled():
                try:
                    self._runtime, self._runtime_ms = future.result()
                    if self._runtime_wait_ms is None:
                        self._runtime_wait_ms = (perf_counter() - self._runtime_wait_started) * 1000
                except VideoError as exc:
                    if not self._cancel_load:
                        self._error = str(exc)
                except Exception:
                    if not self._cancel_load:
                        self._error = "RUNTIME_PREPARATION_FAILED"
            if self._runtime is None:
                self._runtime_key = None
            if not self._cancel_load and not self._window_close:
                self._start_session()
        diagnostic = self._diagnostic_future
        if diagnostic is not None and diagnostic.done():
            self._diagnostic_future = None
            if not self._cancel_load and not diagnostic.cancelled():
                try:
                    self._diagnostic_detail = diagnostic.result()
                except Exception:
                    self._diagnostic_detail = "Metadata inspection unavailable."
        playback = self._playback
        if playback is not None:
            try:
                playback.tick()
            except VideoError as exc:
                playback.quarantine(exc.code)
            except OSError:
                playback.quarantine("NATIVE_CALL_TICK_FAULT")
            if playback.error is not None:
                self._error = playback.error
            if playback.closing or playback.faulted:
                self.viewport.surface.hide()
            if playback.faulted:
                self._timer.stop()
            if playback.destroyed:
                self._playback = None
                self.viewport.retire_surface()
                self._hwnd = 0
                if (
                    playback.open_failed
                    and self._error is not None
                    and (
                        self._error in ("METADATA_PREFLIGHT_REJECTED", "NATIVE_ERROR")
                        or self._error.startswith(("FULL_CLIP_", "HDR_", "NAV_DISPLAY_MATRIX"))
                    )
                    and not self._cancel_load
                    and not self._window_close
                ):
                    self._diagnostic_future = self._executor.submit(
                        inspect_rejected_sources,
                        self._paths,
                        self._seconds,
                        self._archive,
                        self._diagnostic_cancel,
                        **({"phone_comparison": True} if self._phone_comparison else {}),
                    )
            else:
                snap = playback.snapshot
                if snap is not None and snap.width and snap.height:
                    aspect = (
                        snap.width
                        / snap.height
                        * (2 if len(self._paths) == 2 and not self._phone_comparison else 1)
                    )
                    self.viewport.set_aspect(aspect)
        self._refresh()
        if self._future is None and self._playback is None and self._diagnostic_future is None:
            self._timer.stop()
            if self._window_close:
                self.close()

    @staticmethod
    def _set_information(label: QLabel, text: str) -> None:
        # Keep full diagnostics available even when the fixed display area clips them.
        if label.text() == text and label.toolTip():
            return
        label.setText(text)
        label.setToolTip("<qt>" + escape(text).replace("\n", "<br>") + "</qt>")

    def _refresh_progress(
        self, *, loading: bool, seeking: bool, target: int | None, indexed: int | None
    ) -> bool:
        """Delay transient seeks; retain the progress row without animating when hidden."""
        if seeking and not loading and not self._error and not self._cancel_load:
            now = perf_counter()
            if self._seek_progress_since is None:
                self._seek_progress_since = now
            slow_seek = now - self._seek_progress_since >= _SEEK_PROGRESS_DELAY_S
        else:
            self._seek_progress_since = None
            slow_seek = False
        visible = (loading or slow_seek) and not self._error and not self._cancel_load
        if visible:
            measured = (
                slow_seek and target is not None and indexed is not None and indexed <= target
            )
            maximum = target + 1 if measured and target is not None else 0
            fmt = "Verified %v / %m sets" if measured else ""
            if self.progress.maximum() != maximum:
                self.progress.setRange(0, maximum)
            if self.progress.format() != fmt:
                self.progress.setFormat(fmt)
            if measured and indexed is not None and self.progress.value() != indexed:
                self.progress.setValue(indexed)
        if self.progress.isHidden() == visible:
            self.progress.setVisible(visible)
        return slow_seek

    def _refresh(self) -> None:
        playback = self._playback
        s = playback.snapshot if playback else None
        busy = (
            self._future is not None or playback is not None or self._diagnostic_future is not None
        )
        if not busy:
            self.sources.setText(_SOURCE_HINT)
            self.sources.setToolTip("")
        interactive = bool(playback and playback.interactive and not self._window_close)
        playing = bool(s and s.state == State.PLAYING)
        self.open_button.setEnabled(not busy and not self._window_close and not self._fatal_runtime)
        self.prefix.setEnabled(not busy and not self._window_close and not self._fatal_runtime)
        self.phone_compare.setEnabled(
            not busy and not self._window_close and not self._fatal_runtime
        )
        self.manual_alignment.setEnabled(
            not busy and not self._window_close and not self._fatal_runtime
        )
        if not busy and self.prefix.value() > 0 and not self.phone_compare.isChecked():
            self.fast_seek.setChecked(False)
        self.fast_seek.setEnabled(
            not busy
            and not self._window_close
            and not self._fatal_runtime
            and (self.prefix.value() == 0 or self.phone_compare.isChecked())
        )
        self.close_button.setEnabled(busy and not (playback and playback.faulted))
        self.play_button.setEnabled(interactive)
        self.play_button.setText("Pause" if playing else "Play")
        self.stop_button.setEnabled(interactive)
        self.previous_button.setEnabled(interactive and not playing)
        self.next_button.setEnabled(interactive and not playing)
        self.timeline.setEnabled(interactive)
        self.timeline.blockSignals(True)
        count = s.expected_sets if s else None
        self.timeline.setRange(0, (count or 1) - 1)
        displayed = s.display_position if s else None
        provisional = s.provisional_position if s else None
        if not self.timeline.isSliderDown():
            self.timeline.setValue(displayed if displayed is not None else 0)
        self.timeline.blockSignals(False)
        if s is not None and count is not None:
            position = "—" if displayed is None else str(displayed + 1)
            label = f"Frame {position} / {count}"
            if provisional is not None:
                label += " · Preview (unverified)"
            elif s.locally_verified_position:
                label += " · Local proof"
            label += f" · verified {s.indexed_sets}"
            if s.container_sets is not None:
                if s.indexed_sets < count:
                    label += (
                        f" · Container {s.container_sets}, estimated playable {count}"
                        " (EOF pending)"
                    )
                elif s.container_sets > count:
                    label += (
                        f" · Container {s.container_sets}, playable {count}"
                        f" ({s.container_sets - count} excluded by presentation timeline)"
                    )
            if self._frame_offsets is not None and s.alignment_starts:
                starts = s.alignment_starts
                label += f" · aligned {count} sets"
                if s.position is not None:
                    frames = "/".join(str(start + s.position + 1) for start in starts)
                    label += f" · source frames {frames}"
            self._set_information(self.position, label)
        else:
            self._set_information(self.position, "Frame —")
        loading = self._future is not None or bool(
            playback
            and not playback.closing
            and not playback.faulted
            and (
                s is None
                or playback.priming
                or s.state == State.OPENING
                or (playback.pending is not None and playback.pending.command == Command.OPEN)
            )
        )
        seeking = bool(
            playback
            and not playback.closing
            and not playback.faulted
            and playback.seek_target is not None
        )
        # Until the first verified Present, the picture is still the provisional
        # preview. Show the same reserved progress row while native prefill works.
        reconciling = bool(playing and provisional is not None and playback)
        target = (
            playback.seek_target
            if seeking and playback is not None
            else provisional
            if reconciling
            else None
        )
        slow_seek = self._refresh_progress(
            loading=loading,
            seeking=seeking or reconciling,
            target=target,
            indexed=s.indexed_sets if s is not None else None,
        )
        if (playback and playback.faulted) or self._fatal_runtime:
            self._set_information(
                self.status,
                f"Video error: {self._error}. Native session faulted; polling disabled. "
                "Save your work and restart PixelScope. "
                "If a native surface is retained, close requires process termination.",
            )
        elif playback and playback.closing:
            elapsed = perf_counter() - (playback.closing_started or perf_counter())
            prefix = f"Video error: {self._error}. " if self._error else ""
            cleanup = f"Releasing native session ({elapsed:.1f} s)."
            if playback.shutdown_error:
                cleanup = f"Shutdown request failed: {playback.shutdown_error}. Retry Close videos."
            elif elapsed >= 10:
                cleanup += " Waiting for decoder/driver cleanup; do not reopen yet."
            self._set_information(self.status, prefix + cleanup)
        elif self._diagnostic_future is not None:
            diagnostic_status = (
                "Cancelling metadata inspection…"
                if self._cancel_load
                else "Inspecting rejected source metadata (up to 5 s per source)…"
            )
            self._set_information(
                self.status,
                f"Video error: {self._error}. Native session released. " + diagnostic_status,
            )
        elif self._error:
            hint = (
                "Check range, HDR format, frame rate, codec and rotation. "
                if self._error == "METADATA_PREFLIGHT_REJECTED"
                else ""
            )
            if self._error in (
                "FAST_PREVIEW_RUNTIME_UNAVAILABLE",
                "LOCAL_PROOF_RUNTIME_UNAVAILABLE",
            ):
                hint = "Disable Fast seek, or use the matching candidate runtime. "
            if self._error == "PHONE_COMPARISON_RUNTIME_UNAVAILABLE":
                hint = (
                    "This DLL does not export phone comparison. Update the app checkout, "
                    "close PixelScope and run scripts/prepare_video_owner_runtime.ps1 with "
                    "the locked FFmpeg archive; restart using that PowerShell. "
                )
            detail = (
                f"\nIndependent metadata check:\n{self._diagnostic_detail}"
                if self._diagnostic_detail
                else ""
            )
            self._set_information(
                self.status, f"Video error: {self._error}. {hint}{detail}".rstrip()
            )
        elif self._future is not None:
            elapsed = perf_counter() - self._runtime_started
            self._set_information(
                self.status,
                "Cancelling…"
                if self._cancel_load
                else f"Verifying pinned native runtime DLLs ({elapsed:.1f} s)…",
            )
        elif playback and playback.priming:
            self._set_information(
                self.status, f"Presenting first frame set ({len(self._paths)} sources)…"
            )
        elif seeking:
            if slow_seek and target is not None:
                self._set_information(self.status, f"Seeking to frame {target + 1}…")
        elif reconciling:
            self._set_information(
                self.status, "Verifying preview before playback… Pause or Stop to cancel."
            )
        elif loading:
            self._set_information(
                self.status,
                "Opening source and checking full clip metadata…"
                if self._seconds == 0
                else f"Opening {len(self._paths)} streams and verifying initial frame set…",
            )
        elif s is not None:
            metrics = (
                f"{s.state.name.title()} · source {s.fps:.3f} fps · "
                f"sets {s.play_sets} · presented {s.play_presented} · dropped {s.play_dropped}"
                f" · queue peak {s.queue_peak_sets}"
            )
            if provisional is not None:
                metrics = "Unverified preview · " + metrics
            elif s.locally_verified_position:
                metrics = "Local proof · " + metrics
            elif playback and playback.fast_preview and s.state == State.READY:
                metrics = "No active frame (last image may remain) · " + metrics
            if s.recovery_counts is not None:
                gap, reopen, seal = s.recovery_counts
                metrics += f" · recovery gap {gap} / reopen {reopen} / seal {seal}"
            if self._runtime_ms is not None:
                metrics += f" · runtime verification/load {self._runtime_ms:.0f} ms"
            if self._runtime_wait_ms is not None:
                metrics += f" · runtime wait after selection {self._runtime_wait_ms:.0f} ms"
            if playback is not None and playback.open_ms is not None:
                metrics += f" · open {playback.open_ms:.0f} ms"
            if playback is not None and playback.first_frame_ms is not None:
                metrics += f" · first frame incl. open {playback.first_frame_ms:.0f} ms"
            if playback is not None and playback.first_present_ms is not None:
                metrics += f" · first play present {playback.first_present_ms:.0f} ms"
            if playback is not None and playback.last_seek_ms is not None:
                metrics += f" · seek {playback.last_seek_ms:.0f} ms ({playback.last_seek_kind})"
            if not playing and s.play_wall_s > 0:
                metrics += f" · measured {s.play_presented / s.play_wall_s:.3f} present fps"
            self._set_information(self.status, metrics)
        else:
            self._set_information(self.status, "Ready to open videos (native GPU rendering).")

    def _submit(self, command: Command, ordinal: int = 0) -> None:
        if self._playback is not None and not self._window_close:
            self._playback.submit(command, ordinal)
            if self._playback.faulted:
                self._error = self._playback.error
                self.viewport.surface.hide()
                self._timer.stop()
            self._refresh()

    def _play_or_pause(self) -> None:
        playback = self._playback
        s = playback.snapshot if playback else None
        self._submit(Command.PAUSE if s and s.state == State.PLAYING else Command.PLAY)

    def _stop(self) -> None:
        self._submit(Command.STOP)

    def _seek_from_slider(self, ordinal: int) -> None:
        self._submit(Command.SEEK, ordinal)

    def _previous(self) -> None:
        self._step(-1)

    def _next(self) -> None:
        self._step(1)

    def _step(self, delta: int) -> None:
        playback = self._playback
        s = playback.snapshot if playback else None
        if s is None or not s.expected_sets:
            return
        displayed = s.display_position
        target = 0 if displayed is None else min(s.expected_sets - 1, max(0, displayed + delta))
        self._submit(Command.SEEK, target)

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._playback is not None and self._playback.faulted:
            event.ignore()
            return
        self._window_close = True
        if self._dialog_active:
            # Do not destroy the dialog owner inside its nested event loop.
            event.ignore()
            return
        if self._prefetch is not None:
            # Drain or cancel the unused worker using the normal close path.
            self._future, self._prefetch = self._prefetch, None
            self._timer.start()
        if (
            self._future is not None
            or self._playback is not None
            or self._diagnostic_future is not None
        ):
            self.close_videos()
            if self._playback is not None and self._playback.faulted:
                self._window_close = False
            event.ignore()
            return
        self._timer.stop()
        if not self._closed:
            self._closed = True
            self._executor.shutdown(wait=False, cancel_futures=True)
            self.closed.emit()
        event.accept()
