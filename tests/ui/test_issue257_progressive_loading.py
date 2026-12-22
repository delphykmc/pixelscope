"""Actual Qt/worker integration with deterministic synthetic I/O gates."""
from __future__ import annotations

from pathlib import Path
from threading import Event, get_ident

import cv2
import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt, QTimer

from pixelscope.app.bootstrap import compose_main_window_presentation
from pixelscope.app.main_window import MainWindow
from pixelscope.core.performance_settings import PerformanceSettings
from pixelscope.core.roi import RoiBounds
from pixelscope.io.path_discovery import ImageInput
from pixelscope.workers import image_load_worker
from pixelscope.workers.task_worker import TaskError

pytestmark = pytest.mark.usefixtures("isolated_synced_qsettings")


@pytest.mark.parametrize(("blocked_index", "initial_resident"), [(0, False), (1, False), (1, True)])
def test_ready_tile_paints_while_other_read_is_blocked(
    qtbot,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    blocked_index: int,
    initial_resident: bool,
) -> None:
    paths = [tmp_path / f"source-{index}.png" for index in range(2)]
    for index, path in enumerate(paths):
        assert cv2.imwrite(str(path), np.full((64, 96, 3), index + 300, dtype=np.uint16))

    window = MainWindow(performance_settings=PerformanceSettings(preload_enabled=False))
    qtbot.addWidget(window)
    compose_main_window_presentation(window)
    window.show()
    started, release = Event(), Event()
    read = image_load_worker.read_image
    gui_thread = get_ident()
    calls: list[Path] = []

    def gated_read(path: Path):
        assert get_ident() != gui_thread
        calls.append(path)
        if path == paths[blocked_index]:
            started.set()
            assert release.wait(timeout=15), "test failed to release the synthetic I/O gate"
        return read(path)

    monkeypatch.setattr(image_load_worker, "read_image", gated_read)
    ids = window._register_inputs(
        tuple(ImageInput(path) for path in paths), resolve_raw_profiles=False
    )
    ready_id = ids[1 - blocked_index]
    blocked_id = ids[blocked_index]
    painted: list[str] = []
    for viewer in window.multi_compare_view.viewers:
        viewer.first_frame_painted.connect(painted.append)

    try:
        if initial_resident:
            tree = window.document_list
            first = tree.document_item(ready_id)
            second = tree.document_item(blocked_id)
            assert first is not None and second is not None
            tree.scrollToItem(first)
            qtbot.mouseClick(
                tree.viewport(),
                Qt.MouseButton.LeftButton,
                pos=tree.visualItemRect(first).center(),
            )
            qtbot.waitUntil(lambda: window.viewer.document is window.documents[ready_id])
            tree.scrollToItem(second)
            qtbot.mouseClick(
                tree.viewport(),
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.ControlModifier,
                pos=tree.visualItemRect(second).center(),
            )
        else:
            window._select_document_ids(ids)
        qtbot.waitUntil(started.is_set)
        qtbot.waitUntil(lambda: window.documents[ready_id].source is not None)
        assert window.documents[blocked_id].source is None
        assert window.central_stack.currentWidget() is window.multi_compare_view
        # The read is still deliberately blocked: the first paint must not
        # depend on the other worker or on an arbitrary elapsed-time delay.
        qtbot.waitUntil(lambda: ready_id in painted, timeout=3000)
        ready = next(
            v
            for v in window.multi_compare_view.visible_viewers
            if v.document is window.documents[ready_id]
        )
        assert ready.current_roi_bounds() is None
        turns: list[bool] = []
        QTimer.singleShot(0, lambda: turns.append(True))
        qtbot.waitUntil(lambda: bool(turns))
        assert not release.is_set()
        ready.zoom_100_percent()
        assert ready.measure_physical_zoom().percent == pytest.approx(100, abs=2)
    finally:
        release.set()
    qtbot.waitUntil(lambda: not window._workers, timeout=5000)
    qtbot.waitUntil(lambda: blocked_id in painted, timeout=5000)
    assert ready.measure_physical_zoom().percent == pytest.approx(100, abs=2)
    assert sorted(calls) == paths
    assert [d.document_id for d in window.selected_documents] == ids
    window.close()


@pytest.mark.parametrize("blocked_index", [0, 1])
def test_mixed_shape_initial_fit_is_primary_not_completion_order(
    qtbot, monkeypatch, tmp_path, blocked_index
):
    paths = [tmp_path / f"mixed-{index}.png" for index in range(2)]
    for path, shape in zip(paths, [(180, 640), (440, 120)], strict=True):
        assert cv2.imwrite(str(path), np.full((*shape, 3), 300, dtype=np.uint16))
    window = MainWindow(performance_settings=PerformanceSettings(preload_enabled=False))
    qtbot.addWidget(window)
    compose_main_window_presentation(window)
    window.resize(1400, 880)
    window.show()
    started, release = Event(), Event()
    read = image_load_worker.read_image

    def gated_read(path):
        if path == paths[blocked_index]:
            started.set()
            assert release.wait(15)
        return read(path)

    monkeypatch.setattr(image_load_worker, "read_image", gated_read)
    ids = window._register_inputs(
        tuple(ImageInput(path) for path in paths), resolve_raw_profiles=False
    )
    try:
        window._select_document_ids(ids)
        qtbot.waitUntil(started.is_set)
        qtbot.waitUntil(lambda: window.documents[ids[1 - blocked_index]].source is not None)
        assert window.documents[ids[blocked_index]].source is None
        assert window.multi_compare_view._pending_initial_fit is not None
        release.set()
        qtbot.waitUntil(lambda: not window._workers, timeout=5000)
        viewers = window.multi_compare_view._ready_viewers()
        assert len(viewers) == 2
        assert viewers[0].document.document_id == ids[0]
        qtbot.waitUntil(
            lambda: all(
                v.measure_physical_zoom().valid and not v._geometry_timer.isActive()
                for v in viewers
            )
        )

        def geometry():
            return [
                (v.measure_physical_zoom().percent, np.asarray(v.view_box.viewRange()))
                for v in viewers
            ]

        actual = geometry()
        window.fit_image()
        expected = geometry()
        for (percent, ranges), (fit_percent, fit_ranges) in zip(actual, expected, strict=True):
            assert percent == pytest.approx(fit_percent, rel=0.02)
            np.testing.assert_allclose(ranges, fit_ranges, atol=2, rtol=0.02)
    finally:
        release.set()
        window.close()


@pytest.mark.parametrize("fits_late_peer", [True, False])
def test_partial_roi_waits_for_small_peer_and_never_exports_subset(
    qtbot, monkeypatch, tmp_path, fits_late_peer
):
    paths = [tmp_path / f"roi-peer-{index}.png" for index in range(2)]
    for path, shape in zip(paths, [(256, 256), (64, 96)], strict=True):
        assert cv2.imwrite(str(path), np.full((*shape, 3), 300, dtype=np.uint16))
    window = MainWindow(performance_settings=PerformanceSettings(preload_enabled=False))
    qtbot.addWidget(window)
    compose_main_window_presentation(window)
    window.show()
    started, release = Event(), Event()
    read = image_load_worker.read_image

    def gated_read(path):
        if path == paths[1]:
            started.set()
            assert release.wait(15)
        return read(path)

    monkeypatch.setattr(image_load_worker, "read_image", gated_read)
    ids = window._register_inputs(
        tuple(ImageInput(path) for path in paths), resolve_raw_profiles=False
    )
    panel = window.comparison_analysis_panel
    export = window.analysis_export_controller
    try:
        window._select_document_ids(ids)
        qtbot.waitUntil(started.is_set)
        qtbot.waitUntil(lambda: window.documents[ids[0]].source is not None)
        # The late smaller peer either validates or invalidates this ROI.
        bounds = RoiBounds(10, 10, 32, 32) if fits_late_peer else RoiBounds(120, 120, 32, 32)
        assert window._shared_roi_changed(bounds)
        assert window._shared_roi is not None
        assert panel._worker is None
        assert panel.get_current_analysis_token() is None
        # Generic selection/navigation refresh must not override the export
        # controller, even when column headers exist in an empty table.
        window._update_action_states()
        assert not export.statistics_action.isEnabled()
        assert not export.statistics_toolbar_action.isEnabled()
        assert not export.statistics_copy_button.isEnabled()
        assert not export.histogram_action.isEnabled()
        assert "Waiting" in panel.status.text()
        line_panel = window.line_profile_panel
        assert line_panel._worker is None
        line_panel._on_error(
            "obsolete", None, 0, TaskError("obsolete", None, 0, "stale", "OSError", "")
        )
        assert "stale" not in line_panel.status.text()
        with pytest.raises(OSError, match="updating"):
            panel.export_csv(tmp_path / "partial.csv")
        release.set()
        qtbot.waitUntil(lambda: not window._workers, timeout=5000)
        qtbot.waitUntil(lambda: panel.get_current_analysis_token() is not None, timeout=5000)
        expected = bounds if fits_late_peer else None
        assert window._shared_roi == expected
        assert all(
            v.current_roi_bounds() == expected for v in window.multi_compare_view._ready_viewers()
        )
        assert len(panel.last_results) == 2
        assert panel.get_current_analysis_token().roi_ref == (
            (bounds.x, bounds.y, bounds.width, bounds.height) if fits_late_peer else None
        )
        window._update_action_states()
        assert export.statistics_action.isEnabled()
        assert export.statistics_toolbar_action.isEnabled()
        assert export.statistics_copy_button.isEnabled()
    finally:
        release.set()
        window.close()


def test_error_tile_publishes_before_slow_peer_and_recovers_on_retry(qtbot, monkeypatch, tmp_path):
    paths = [tmp_path / f"error-peer-{index}.png" for index in range(3)]
    for path in paths:
        assert cv2.imwrite(str(path), np.full((64, 96, 3), 300, dtype=np.uint16))
    window = MainWindow(performance_settings=PerformanceSettings(preload_enabled=False))
    qtbot.addWidget(window)
    compose_main_window_presentation(window)
    window.show()
    window._load_pool.setMaxThreadCount(3)
    release, slow_started, fail_once = Event(), Event(), Event()
    retry_started, retry_release, hold_failure = Event(), Event(), Event()
    fail_once.set()
    read = image_load_worker.read_image

    def gated_read(path):
        if path == paths[1] and fail_once.is_set():
            if hold_failure.is_set():
                retry_started.set()
                assert retry_release.wait(15)
            raise OSError("synthetic decode failure")
        if path == paths[2]:
            slow_started.set()
            assert release.wait(15)
        return read(path)

    monkeypatch.setattr(image_load_worker, "read_image", gated_read)
    ids = window._register_inputs(
        tuple(ImageInput(path) for path in paths), resolve_raw_profiles=False
    )
    panel = window.comparison_analysis_panel
    export = window.analysis_export_controller
    try:
        window._select_document_ids(ids)
        qtbot.waitUntil(slow_started.is_set)
        qtbot.waitUntil(lambda: window.documents[ids[1]].loading_state == "error")
        qtbot.waitUntil(lambda: window.documents[ids[0]].source is not None)
        failed = window.documents[ids[1]]
        tile = next(
            v for v in window.multi_compare_view.visible_viewers if v.presented_document is failed
        )
        assert tile.document is None
        assert not tile._loading_timer.isActive()
        assert "Load failed" in tile.header.meta.text()
        assert not release.is_set()
        assert "incomplete" in panel.status.text()
        window._update_action_states()
        assert not export.statistics_action.isEnabled()
        assert not export.statistics_toolbar_action.isEnabled()
        assert not export.statistics_copy_button.isEnabled()
        old_token = window._load_tokens[ids[1]]
        old_generation = failed.generation
        release.set()
        qtbot.waitUntil(lambda: not window._workers, timeout=5000)
        assert window.structured_status.task.text() == "Error"
        assert panel.get_current_analysis_token() is None
        assert not export.histogram_action.isEnabled()

        # Removing the unavailable member restores ordinary complete analysis.
        window._select_document_ids([ids[0], ids[2]])
        qtbot.waitUntil(lambda: panel.get_current_analysis_token() is not None, timeout=5000)
        assert len(panel.last_results) == 2
        fail_once.clear()
        window._mark_document_for_reload(ids[1])
        window._select_document_ids(ids)
        qtbot.waitUntil(lambda: not window._workers, timeout=5000)
        qtbot.waitUntil(lambda: panel.get_current_analysis_token() is not None, timeout=5000)
        assert len(panel.last_results) == 3
        assert window.documents[ids[1]].generation == old_generation + 1
        current = window.documents[ids[1]]
        window._load_failed(
            ids[1],
            paths[1],
            TaskError("obsolete", ids[1], old_generation, "stale", "OSError", ""),
            old_token,
        )
        assert window.documents[ids[1]] is current
        assert window.structured_status.task.text() == "Ready"
        assert export.statistics_action.isEnabled()

        # A reread may retain its previous preview while pending, but a
        # terminal failure must not retain old pixels or result authority.
        fail_once.set()
        hold_failure.set()
        window._mark_document_for_reload(ids[1])
        window._render_selection(preserve_view=True)
        qtbot.waitUntil(retry_started.is_set)
        pending = window.documents[ids[1]]
        tile = next(
            v for v in window.multi_compare_view.visible_viewers if v.presented_document is pending
        )
        assert tile.document is current
        old_roi, old_line = window._shared_roi, window._shared_line
        points = (QPointF(10, 10), QPointF(30, 30))
        # Scene fallback must not commit against old pixels after viewport
        # input has rejected a pending replacement.
        assert not tile._on_roi_dragged(points, True)
        tile._on_line_dragged(points, True)
        assert window._shared_roi == old_roi and window._shared_line == old_line
        retry_release.set()
        qtbot.waitUntil(lambda: not window._workers, timeout=5000)
        failed = window.documents[ids[1]]
        assert failed.loading_state == "error"
        tile = next(
            v for v in window.multi_compare_view.visible_viewers if v.presented_document is failed
        )
        assert tile.document is None
        assert failed.generation == old_generation + 2
        assert not tile._loading_timer.isActive()
        window._update_action_states()
        assert not export.statistics_action.isEnabled()
        assert not export.statistics_toolbar_action.isEnabled()
        assert not export.statistics_copy_button.isEnabled()
    finally:
        release.set()
        retry_release.set()
        window.close()
