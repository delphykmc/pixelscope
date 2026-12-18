"""Two real decoded, painted tiles with gated Stat and actual viewport input."""

from __future__ import annotations

from pathlib import Path
from threading import Event, get_ident

import cv2
import numpy as np
import pyqtgraph as pg
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt, QTimer
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from pixelscope.app.bootstrap import compose_main_window_presentation
from pixelscope.app.main_window import MainWindow
from pixelscope.core.performance_settings import PerformanceSettings
from pixelscope.io.path_discovery import ImageInput
from pixelscope.ui import comparison_analysis_panel as analysis
from pixelscope.workers import image_load_worker

pytestmark = pytest.mark.usefixtures("isolated_synced_qsettings")


def _position(viewer, x, y):
    return viewer._graphics.mapFromScene(viewer.view_box.mapViewToScene(QPointF(x, y)))


def _send(viewer, kind, pos, button, buttons, modifiers):
    viewport = viewer._graphics.viewport()
    event = QMouseEvent(
        kind,
        QPointF(pos),
        QPointF(viewport.mapToGlobal(pos)),
        button,
        buttons,
        modifiers,
    )
    QApplication.sendEvent(viewport, event)


def _drag(viewer, start, end, *, ctrl=True, release_ctrl=False):
    left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
    modifier = Qt.KeyboardModifier.ControlModifier if ctrl else Qt.KeyboardModifier.NoModifier
    a, b = _position(viewer, *start), _position(viewer, *end)
    assert viewer._graphics.viewport().rect().contains(a)
    assert viewer._graphics.viewport().rect().contains(b)
    _send(viewer, QEvent.Type.MouseButtonPress, a, left, left, modifier)
    _send(viewer, QEvent.Type.MouseMove, b, none, left, modifier)
    _send(
        viewer,
        QEvent.Type.MouseButtonRelease,
        b,
        left,
        none,
        Qt.KeyboardModifier.NoModifier if release_ctrl else modifier,
    )


def _settled(panel):
    token = panel.get_current_analysis_token()
    return (
        panel._worker is None
        and token is not None
        and token == panel.get_presented_analysis_token()
    )


@pytest.mark.parametrize("code_max", [4095, 65535], ids=["12bit-in-u16", "16bit"])
def test_two_painted_tiles_keep_interaction_during_superseded_statistics(
    qtbot, monkeypatch, tmp_path: Path, code_max: int
):
    paths = [tmp_path / f"synthetic-{i}.png" for i in range(2)]
    for index, path in enumerate(paths):
        assert cv2.imwrite(str(path), np.full((256, 256, 3), code_max - index, np.uint16))

    window = MainWindow(performance_settings=PerformanceSettings(preload_enabled=False))
    qtbot.addWidget(window)
    compose_main_window_presentation(window)
    window.resize(1500, 900)
    window.show()
    panel = window.comparison_analysis_panel
    gui_thread = get_ident()
    reads = []
    stats = []
    started, release = Event(), Event()
    read, compute = image_load_worker.read_image, analysis.analyze_roi

    def tracked_read(path):
        assert get_ident() != gui_thread
        reads.append(path)
        return read(path)

    def gated_compute(source, bounds, *args):
        assert get_ident() != gui_thread
        stats.append(bounds)
        if bounds.width < 256 and not started.is_set():
            started.set()
            assert release.wait(15)
        return compute(source, bounds, *args)

    monkeypatch.setattr(image_load_worker, "read_image", tracked_read)
    monkeypatch.setattr(analysis, "analyze_roi", gated_compute)
    ids = window._register_inputs(tuple(ImageInput(p) for p in paths), resolve_raw_profiles=False)
    painted = set()
    for viewer in window.multi_compare_view.viewers:
        viewer.first_frame_painted.connect(painted.add)
    rate = pg.getConfigOption("mouseRateLimit")
    pg.setConfigOption("mouseRateLimit", 0)
    try:
        window._select_document_ids(ids)
        qtbot.waitUntil(lambda: set(ids) <= painted and _settled(panel), timeout=5000)
        assert window.central_stack.currentWidget() is window.multi_compare_view
        first, second = window.multi_compare_view.visible_viewers
        documents = tuple(v.document for v in (first, second))
        arrays = tuple(d.source for d in documents)
        window.fit_image()
        qtbot.wait(30)
        # No filesystem metadata probes on resident selected source paths.
        resolve, stat = Path.resolve, Path.stat

        def guard_resolve(path, *args, **kwargs):
            assert get_ident() != gui_thread or path not in paths
            return resolve(path, *args, **kwargs)

        def guard_stat(path, *args, **kwargs):
            assert get_ident() != gui_thread or path not in paths
            return stat(path, *args, **kwargs)

        monkeypatch.setattr(Path, "resolve", guard_resolve)
        monkeypatch.setattr(Path, "stat", guard_stat)
        _drag(first, (20, 20), (220, 220), release_ctrl=True)
        assert window._shared_roi is not None, "Ctrl release must still commit the ROI"
        initial_roi = window._shared_roi
        qtbot.waitUntil(started.is_set)
        old = panel._worker
        assert old is not None and not release.is_set()

        _drag(second, (30, 30), (200, 200))
        latest = window._shared_roi
        assert latest is not None and latest != initial_roi
        assert all(v.current_roi_bounds() == latest for v in (first, second))
        qtbot.waitUntil(lambda: old.is_cancelled and panel._pending_refresh)
        assert panel._worker is old
        turns = []
        QTimer.singleShot(0, lambda: turns.append(True))
        qtbot.waitUntil(lambda: bool(turns))
        # Zoom changes and point sampling go through actual viewer surfaces.
        first.zoom_100_percent()
        assert first.measure_physical_zoom().percent == pytest.approx(100, abs=2)
        first.zoom_by(2)
        before_pan = first.view_box.viewRange()
        # Pan within the zoomed viewport, with no Ctrl modifier; it must not
        # turn into an ROI after completing the previous Ctrl drag.
        center = first.view_box.mapSceneToView(first.view_box.sceneBoundingRect().center())
        _drag(first, (center.x(), center.y()), (center.x() + 12, center.y() + 12), ctrl=False)
        assert first.view_box.viewRange() != before_pan
        assert window._shared_roi == latest
        window.fit_image()
        pos = _position(second, 100, 100)
        _send(
            second,
            QEvent.Type.MouseMove,
            pos,
            Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        assert second._vertical_cursor.isVisible()
        assert str(code_max) in window.structured_status.pixel_value.text()
        assert str(code_max - 1) in window.structured_status.pixel_value.text()
        assert not release.is_set()
        assert reads.count(paths[0]) == reads.count(paths[1]) == 1
        assert all(d.source is array for d, array in zip(documents, arrays, strict=True))
        release.set()
        qtbot.waitUntil(lambda: _settled(panel), timeout=5000)
        assert len(panel.last_results) == 2
        assert all(result.bounds == latest for result in panel.last_results)

        # Same committed ROI and same inputs settle through the cache without I/O.
        old_results = panel.last_results
        count = len(stats)
        window._shared_roi_changed(initial_roi)
        qtbot.waitUntil(lambda: _settled(panel))
        window._shared_roi_changed(latest)
        qtbot.waitUntil(lambda: _settled(panel))
        assert all(a is b for a, b in zip(old_results, panel.last_results, strict=True))
        assert len(stats) == count + 2
        count = len(stats)
        for _ in range(3):
            window.set_layout_mode("Single View")
            assert window.central_stack.currentWidget() is window.viewer
            window.set_layout_mode("Multi View")
            assert window.central_stack.currentWidget() is window.multi_compare_view
            qtbot.waitUntil(lambda: _settled(panel))
            assert all(
                v.current_roi_bounds() == latest for v in window.multi_compare_view.visible_viewers
            )
        assert len(stats) == count
        assert sorted(reads) == paths
    finally:
        release.set()
        pg.setConfigOption("mouseRateLimit", rate)
        window.close()


def test_warm_multi_roi_memo_attests_only_on_worker(qtbot, monkeypatch, tmp_path):
    from pixelscope.core.roi import RoiBounds

    paths = [tmp_path / f"memo-{i}.png" for i in range(2)]
    for index, path in enumerate(paths):
        assert cv2.imwrite(str(path), np.full((256, 256, 3), index + 500, np.uint16))
    window = MainWindow(performance_settings=PerformanceSettings(preload_enabled=False))
    qtbot.addWidget(window)
    compose_main_window_presentation(window)
    window.resize(1500, 900)
    window.show()
    memo = window.named_review_coordinator
    memo.show()
    panel = window.comparison_analysis_panel
    ids = window._register_inputs(tuple(ImageInput(p) for p in paths), resolve_raw_profiles=False)
    try:
        window._select_document_ids(ids)
        qtbot.waitUntil(
            lambda: _settled(panel)
            and all(
                v.measure_physical_zoom().valid for v in window.multi_compare_view.visible_viewers
            ),
            timeout=5000,
        )
        first, second = RoiBounds(5, 5, 200, 200), RoiBounds(15, 15, 200, 200)
        for bounds in (first, second):
            assert window._apply_shared_roi(bounds, allow_channel_split=False)
            qtbot.waitUntil(lambda: _settled(panel))
        gui_thread = get_ident()
        resolve = Path.resolve
        resolutions = []

        def tracked_resolve(path, *args, **kwargs):
            if path in paths:
                resolutions.append(get_ident())
                assert get_ident() != gui_thread, "Memo source resolution on GUI thread"
            return resolve(path, *args, **kwargs)

        monkeypatch.setattr(Path, "resolve", tracked_resolve)
        memo.panel.include_statistics.setChecked(True)
        assert window._shared_roi_changed(first)
        qtbot.waitUntil(
            lambda: len(memo.library.document.findings) == 1 and memo._capture_worker is None,
            timeout=5000,
        )
        assert resolutions
        assert not memo._pending_statistics
        assert memo.library.document.findings[0].analysis[0].status == "captured"
        assert len(memo._crops) == 2
    finally:
        window.close()
