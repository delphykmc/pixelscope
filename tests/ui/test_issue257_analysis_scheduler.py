"""Synthetic committed-ROI and latest-request scheduler regression tests."""

from __future__ import annotations

from threading import Event, get_ident

import numpy as np
import pytest

from pixelscope.core.image_document import ImageDocument
from pixelscope.core.roi import RoiBounds
from pixelscope.ui import comparison_analysis_panel as analysis
from pixelscope.workers.task_worker import TaskError


def _document(value: int) -> ImageDocument:
    return ImageDocument.from_array(np.full((256, 256, 3), value, dtype=np.uint16), f"{value}.png")


def _settled(panel: analysis.ComparisonAnalysisPanel) -> bool:
    return (
        panel._worker is None
        and not panel._refresh_timer.isActive()
        and panel.get_current_analysis_token() is not None
        and panel.get_current_analysis_token() == panel.get_presented_analysis_token()
    )


def test_committed_selection_reuses_each_cached_result_without_busy_flash(
    qtbot, monkeypatch: pytest.MonkeyPatch
) -> None:
    panel = analysis.ComparisonAnalysisPanel()
    qtbot.addWidget(panel)
    a, b = _document(100), _document(200)
    bounds = RoiBounds(0, 0, 200, 200)
    calls: list[RoiBounds] = []
    original = analysis.analyze_roi

    def compute(source, roi, *args):
        calls.append(roi)
        return original(source, roi, *args)

    monkeypatch.setattr(analysis, "analyze_roi", compute)
    try:
        panel.set_documents([a], bounds)
        assert panel._refresh_timer.interval() == 0
        qtbot.waitUntil(lambda: _settled(panel))
        first = panel.last_results[0]
        panel.set_documents([b], bounds)
        qtbot.waitUntil(lambda: _settled(panel))
        second = panel.last_results[0]
        assert len(calls) == 2

        # Cache lookup follows the current event turn; never show a fake busy
        # state or send a new numerical task for this accumulated selection.
        panel.set_documents([a, b], bounds)
        assert panel.busy.isHidden()
        panel.flush_pending_analysis()
        assert _settled(panel)
        assert panel.last_results[0] is first
        assert panel.last_results[1] is second
        assert len(calls) == 2
        assert panel.status.text() == ""
    finally:
        panel.shutdown()


def test_rapid_roi_changes_keep_one_worker_and_latest_request(
    qtbot, monkeypatch: pytest.MonkeyPatch
) -> None:
    panel = analysis.ComparisonAnalysisPanel()
    qtbot.addWidget(panel)
    document = _document(300)
    started, release = Event(), Event()
    gui_thread = get_ident()
    calls: list[RoiBounds] = []
    original = analysis.analyze_roi

    def compute(source, bounds, *args):
        assert get_ident() != gui_thread
        calls.append(bounds)
        if len(calls) == 1:
            started.set()
            assert release.wait(timeout=15)
        return original(source, bounds, *args)

    monkeypatch.setattr(analysis, "analyze_roi", compute)
    first = RoiBounds(0, 0, 200, 200)
    latest = RoiBounds(20, 20, 200, 200)
    try:
        panel.set_documents([document], first)
        qtbot.waitUntil(started.is_set)
        old = panel._worker
        assert old is not None
        for index in range(1, 21):
            panel.set_documents([document], RoiBounds(index, index, 200, 200))
            panel.flush_pending_analysis()
            assert panel._worker is old
            assert old.is_cancelled
            assert panel._pending_refresh
            assert panel.get_current_analysis_token() is None
        # Deselect/reselect also must not release the worker slot prematurely.
        panel.clear()
        assert panel._worker is old
        panel.set_documents([document], latest)
        panel.flush_pending_analysis()
        assert panel._worker is old
        assert calls == [first]
        panel._on_error(
            old.task_id,
            None,
            0,
            TaskError(old.task_id, None, 0, "obsolete error", "RuntimeError", ""),
        )
        assert panel.status.text() == "Waiting for previous analysis..."
        release.set()
        qtbot.waitUntil(lambda: _settled(panel), timeout=5000)
        assert calls == [first, latest]
        assert panel.last_results[0].bounds == latest
        assert not panel._pending_refresh
    finally:
        release.set()
        panel.shutdown()


def test_cached_roi_can_publish_before_cancelled_worker_finishes(
    qtbot, monkeypatch: pytest.MonkeyPatch
) -> None:
    panel = analysis.ComparisonAnalysisPanel()
    qtbot.addWidget(panel)
    document = _document(400)
    cached_roi = RoiBounds(0, 0, 200, 200)
    slow_roi = RoiBounds(8, 8, 200, 200)
    started, release = Event(), Event()
    original = analysis.analyze_roi

    def compute(source, bounds, *args):
        if bounds == slow_roi:
            started.set()
            assert release.wait(timeout=15)
        return original(source, bounds, *args)

    monkeypatch.setattr(analysis, "analyze_roi", compute)
    try:
        panel.set_documents([document], cached_roi)
        qtbot.waitUntil(lambda: _settled(panel))
        cached = panel.last_results[0]
        panel.set_documents([document], slow_roi)
        qtbot.waitUntil(started.is_set)
        old = panel._worker
        assert old is not None
        panel.set_documents([document], cached_roi)
        panel.flush_pending_analysis()
        assert panel._worker is old and old.is_cancelled
        assert not release.is_set()
        assert panel.last_results[0] is cached
        assert panel.busy.isHidden()
        assert panel.get_current_analysis_token() is not None
        assert panel.get_current_analysis_token() == panel.get_presented_analysis_token()
        assert panel.get_current_histogram_token() == panel.get_presented_histogram_token()
        release.set()
        qtbot.waitUntil(lambda: _settled(panel))
        assert panel.last_results[0] is cached
    finally:
        release.set()
        panel.shutdown()


def test_retained_plot_and_table_items_are_updated_in_place(qtbot) -> None:
    panel = analysis.ComparisonAnalysisPanel()
    qtbot.addWidget(panel)
    a, b = _document(100), _document(200)
    first_roi = RoiBounds(0, 0, 200, 200)
    second_roi = RoiBounds(3, 3, 100, 100)
    try:
        panel.set_documents([a], first_roi)
        qtbot.waitUntil(lambda: _settled(panel))
        first_cells = tuple(panel.table.item(0, col) for col in range(panel.table.columnCount()))
        panel.set_documents([b], first_roi)
        qtbot.waitUntil(lambda: _settled(panel))
        panel.set_documents([a], first_roi)
        qtbot.waitUntil(lambda: _settled(panel))
        # A changed identity in the same slot is allowed to replace the plot.
        first_curves = tuple(panel._histogram_curves[0])
        hover = panel._histogram_hover_lines[0]
        panel.set_documents([a, b], first_roi)
        panel.flush_pending_analysis()
        assert _settled(panel)
        assert all(
            current.item is old.item and current.y is old.y
            for current, old in zip(panel._histogram_curves[0], first_curves, strict=True)
        )
        assert panel._histogram_hover_lines[0] is hover
        assert all(panel.table.item(0, i) is item for i, item in enumerate(first_cells))

        panel.set_documents([a, b], second_roi)
        qtbot.waitUntil(lambda: _settled(panel))
        assert all(
            current.item is old.item
            for current, old in zip(panel._histogram_curves[0], first_curves, strict=True)
        )
        assert panel._histogram_hover_lines[0] is hover
        for state, counts in zip(
            panel._histogram_curves[0], panel.last_results[0].histogram.counts, strict=True
        ):
            np.testing.assert_array_equal(state.item.getData()[1], counts)
        assert panel.get_current_histogram_token() == panel.get_presented_histogram_token()
        assert all(panel.table.item(0, i) is item for i, item in enumerate(first_cells))
        panel.clear()
        assert not any(panel._histogram_curves)
        assert all(line is None for line in panel._histogram_hover_lines)
    finally:
        panel.shutdown()


def test_pointer_presentation_fences_chart_and_preserves_preview(qtbot, monkeypatch, tmp_path):
    """Hold the chart event turn; a new ROI must revoke even a completed Stat."""
    panel = analysis.ComparisonAnalysisPanel()
    qtbot.addWidget(panel)
    qtbot.addWidget(panel.histogram_panel)
    panel.show()
    panel.histogram_panel.show()
    docs = [_document(100), _document(200)]
    initial = RoiBounds(0, 0, 100, 100)
    second = RoiBounds(2, 2, 90, 90)
    third = RoiBounds(5, 5, 80, 80)
    original_render = panel._render
    settled = []
    panel.analysis_settled.connect(lambda: settled.append(panel.get_presented_analysis_token()))

    def hold_chart(*args, **kwargs):
        original_render(*args, **kwargs)
        panel._histogram_timer.stop()

    def commit(bounds):
        panel.set_roi_input_active(True)
        panel.set_documents(docs, bounds)
        panel.set_roi_input_active(False)

    try:
        panel.set_documents(docs, initial)
        qtbot.waitUntil(lambda: _settled(panel))
        old_curve = panel._histogram_curves[0][0]
        old_count = panel.image_summary.item(0, 3).text()
        monkeypatch.setattr(panel, "_render", hold_chart)
        commit(second)
        assert panel.statistics_activity.pending and panel.histogram_activity.pending
        assert panel.image_summary.item(0, 3).text() == old_count
        assert panel._histogram_curves[0][0] is old_curve
        assert panel.get_current_analysis_token() is None
        with pytest.raises(OSError, match="updating"):
            panel.export_csv(tmp_path / "stale.csv")
        qtbot.waitUntil(lambda: _settled(panel) and panel._pending_histogram is not None)
        assert panel.get_current_analysis_token().roi_ref == (2, 2, 90, 90)
        from PySide6.QtWidgets import QHeaderView

        header = panel.table.horizontalHeader()
        assert header.sectionResizeMode(1) == QHeaderView.ResizeMode.Interactive
        assert all(
            header.sectionSize(column) >= panel.table.sizeHintForColumn(column)
            for column in range(1, panel.table.columnCount())
        )
        assert not panel.statistics_activity.pending and panel.histogram_activity.pending
        assert panel.get_current_histogram_token() is None
        assert panel.get_presented_histogram_token() is None
        with pytest.raises(ValueError):
            panel.read_presented_histogram_series()
        assert panel._histogram_curves[0][0] is old_curve
        assert len(settled) == 1

        # New press pauses queued paint. New commit revokes the old result.
        panel.set_roi_input_active(True)
        panel._finish_deferred_histogram()
        assert panel._histogram_curves[0][0] is old_curve
        panel.set_documents(docs, third)
        panel.set_roi_input_active(False)
        qtbot.waitUntil(lambda: _settled(panel) and panel._pending_histogram is not None)
        assert panel.get_current_histogram_token() is None
        assert len(settled) == 1
        panel._finish_deferred_histogram()
        assert panel.get_current_histogram_token() == panel.get_presented_histogram_token()
        assert panel.get_current_histogram_token().roi_ref == (5, 5, 80, 80)
        assert all(
            not overlay.pending for overlay in (panel.statistics_activity, panel.histogram_activity)
        )
        assert len(settled) == 2
        assert settled[-1].roi_ref == (5, 5, 80, 80)
        np.testing.assert_array_equal(
            panel._histogram_curves[0][0].y, panel.last_results[0].histogram.counts[0]
        )
        # Hidden Pivot graphics are installed on switching to Pivot.
        panel.statistics_view.setCurrentText("Pivot")
        assert panel.pivot_table.rowCount() == 9
        commit(second)
        qtbot.waitUntil(lambda: panel._pending_histogram is not None)
        panel.clear()
        assert header.sectionResizeMode(1) == QHeaderView.ResizeMode.ResizeToContents
        panel._finish_deferred_histogram()
        assert panel.get_presented_histogram_token() is None
        assert not panel.histogram_activity.pending
    finally:
        panel.shutdown()


def test_spinner_is_delayed_nonmodal_and_does_not_change_layout(qtbot):
    from PySide6.QtCore import Qt

    panel = analysis.ComparisonAnalysisPanel()
    qtbot.addWidget(panel)
    panel.resize(450, 700)
    panel.show()
    try:
        overlay = panel.statistics_activity
        size = panel.statistics_stack.size()
        overlay.set_pending(True)
        assert overlay.isHidden()
        assert overlay._delay.isActive()
        overlay.set_pending(True)  # A newer request must not restart the delay.
        assert overlay._delay.isActive()
        overlay._reveal()
        assert overlay.isVisible()
        assert overlay.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        assert panel.statistics_stack.size() == size
        overlay.set_pending(False)
        assert overlay.isHidden()
        assert not overlay._animation.isActive()
        assert not overlay._delay.isActive()
        overlay.set_pending(True)
        panel.shutdown()
        assert not overlay.pending
        assert not overlay._delay.isActive()
    finally:
        panel.shutdown()
