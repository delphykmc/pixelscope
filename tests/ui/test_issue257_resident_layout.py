"""Resident layout-only regression: no unnecessary analysis binding."""

from pathlib import Path
from threading import Event, get_ident

import cv2
import numpy as np
import pytest

from pixelscope.app.bootstrap import compose_main_window_presentation
from pixelscope.app.main_window import MainWindow
from pixelscope.core.performance_settings import PerformanceSettings
from pixelscope.core.roi import RoiBounds
from pixelscope.io.path_discovery import ImageInput
from pixelscope.ui import comparison_analysis_panel as analysis
from pixelscope.workers import image_load_worker

pytestmark = pytest.mark.usefixtures("isolated_synced_qsettings")


@pytest.mark.parametrize(("count", "bits"), [(2, 8), (4, 12), (6, 16)])
def test_resident_layout_reuses_settled_analysis_and_falls_back_on_reload(
    qtbot, monkeypatch, tmp_path, count, bits
):
    paths = [tmp_path / f"resident-{i}.png" for i in range(count)]
    dtype = np.uint8 if bits == 8 else np.uint16
    for index, path in enumerate(paths):
        assert cv2.imwrite(str(path), np.full((128, 160, 3), 2**bits - index - 1, dtype=dtype))
    window = MainWindow(performance_settings=PerformanceSettings(preload_enabled=False))
    qtbot.addWidget(window)
    compose_main_window_presentation(window)
    window.show()
    panel = window.comparison_analysis_panel
    line = window.line_profile_panel
    difference = window.difference_panel
    ids = window._register_inputs(tuple(ImageInput(p) for p in paths), resolve_raw_profiles=False)
    reads = []
    stats = []
    read, calculate = image_load_worker.read_image, analysis.analyze_roi
    started, release, reload_gate = Event(), Event(), Event()

    def tracked_read(path):
        reads.append(path)
        if path == paths[-1] and reload_gate.is_set():
            started.set()
            assert release.wait(15)
        return read(path)

    def tracked_stat(*args, **kwargs):
        stats.append(1)
        return calculate(*args, **kwargs)

    monkeypatch.setattr(image_load_worker, "read_image", tracked_read)
    monkeypatch.setattr(analysis, "analyze_roi", tracked_stat)

    def ready():
        token = panel.get_current_analysis_token()
        return (
            not window._workers
            and panel._worker is None
            and panel._pending_histogram is None
            and token is not None
            and token == panel.get_presented_analysis_token()
            and len(panel.last_results) == count
        )

    try:
        window._select_document_ids(ids)
        qtbot.waitUntil(ready, timeout=5000)
        roi = RoiBounds(10, 10, 32, 32)
        assert window._shared_roi_changed(roi)
        qtbot.waitUntil(ready, timeout=5000)
        token = panel.get_current_analysis_token()
        result = panel.last_results
        arrays = tuple(window.documents[key].source for key in ids)
        read_count, stat_count = len(reads), len(stats)
        calls = []
        original_bind = window._set_comparison_statistics
        original_difference = difference.set_documents
        original_line = line.set_documents
        gui = get_ident()

        def bind(*args, **kw):
            calls.append("statistics")
            return original_bind(*args, **kw)

        def diff_bind(*args, **kw):
            calls.append("difference")
            return original_difference(*args, **kw)

        def line_bind(*args, **kw):
            calls.append("line")
            return original_line(*args, **kw)

        monkeypatch.setattr(window, "_set_comparison_statistics", bind)
        monkeypatch.setattr(difference, "set_documents", diff_bind)
        monkeypatch.setattr(line, "set_documents", line_bind)
        resolve, stat = Path.resolve, Path.stat

        def guard_resolve(path, *args, **kwargs):
            assert get_ident() != gui or path not in paths
            return resolve(path, *args, **kwargs)

        def guard_stat(path, *args, **kwargs):
            assert get_ident() != gui or path not in paths
            return stat(path, *args, **kwargs)

        monkeypatch.setattr(Path, "resolve", guard_resolve)
        monkeypatch.setattr(Path, "stat", guard_stat)
        for _ in range(3):
            window.set_layout_mode("Single View")
            assert window.central_stack.currentWidget() is window.viewer
            window.set_layout_mode("Multi View")
            assert window.central_stack.currentWidget() is window.multi_compare_view
            assert all(
                v.current_roi_bounds() == roi for v in window.multi_compare_view.visible_viewers
            )
            assert panel.get_current_analysis_token() == token
            assert panel.last_results is result
            assert window.analysis_export_controller.statistics_action.isEnabled()
        assert calls == []
        assert len(reads) == read_count
        assert len(stats) == stat_count
        assert all(
            window.documents[key].source is array for key, array in zip(ids, arrays, strict=True)
        )

        # An explicitly replaced generation must follow the full path, even
        # when the only requested UI operation is switching layout.
        monkeypatch.setattr(Path, "resolve", resolve)
        monkeypatch.setattr(Path, "stat", stat)
        reload_gate.set()
        window._mark_document_for_reload(ids[-1])
        window.set_layout_mode("Single View")
        qtbot.waitUntil(started.is_set)
        assert {"statistics", "difference", "line"} <= set(calls)
        assert panel.get_current_analysis_token() is None
        assert not window.analysis_export_controller.statistics_action.isEnabled()
        release.set()
        qtbot.waitUntil(ready, timeout=5000)
        assert panel.get_current_analysis_token() != token
        assert window.analysis_export_controller.statistics_action.isEnabled()
    finally:
        release.set()
        window.close()
