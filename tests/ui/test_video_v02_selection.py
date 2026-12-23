from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import Qt
from scripts.video_v01_fixtures import FIXTURE_DIR

from pixelscope.app.bootstrap import compose_main_window_presentation
from pixelscope.app.main_window import MainWindow
from pixelscope.core.image_document import ImageDocument
from pixelscope.core.roi import RoiBounds

pytestmark = pytest.mark.usefixtures("isolated_qsettings")


def _ids(window):
    return tuple(
        str(item.data(0, Qt.ItemDataRole.UserRole))
        for item in window.document_list.selected_document_items()
    )


@pytest.mark.parametrize("composed", [False, True])
def test_video_files_selection_preserves_image_context(qtbot, composed):
    window = MainWindow()
    qtbot.addWidget(window)
    if composed:
        compose_main_window_presentation(window)
    window.show()
    a = ImageDocument.from_array(np.zeros((240, 320, 3), dtype=np.uint8), "still")
    window.add_document(a)
    roi = RoiBounds(30, 40, 80, 90)
    window._shared_roi_changed(roi)
    window.viewer.zoom_100_percent()
    old_range = window.viewer.view_box.viewRange()
    window.bottom_dock.show()
    if composed:
        window.named_review_coordinator.show()
        window.named_review_coordinator.panel.record_button.setChecked(False)
    try:
        window.open_video_paths((FIXTURE_DIR / "h264_long_gop.mp4", FIXTURE_DIR / "mjpeg.avi"))
        panel = window.video_panel
        assert panel is not None
        qtbot.waitUntil(lambda: panel.presentation is not None, timeout=10000)
        assert window.central_stack.currentWidget() is panel
        assert window.selected_documents == []
        assert window.current_comparison_documents() == []
        assert list(window.documents) == [a.document_id]
        assert window._selection_order == [a.document_id]
        assert window._shared_roi == roi
        assert window.bottom_dock.isHidden()
        if composed:
            assert window.named_review_coordinator.dock.isHidden()
            assert not any(s.isEnabled() for s in window.central_stack._display_gain_shortcuts)
        assert window.analysis_tabs.parentWidget().isHidden()
        assert not window.action_map["Export Statistics CSV..."].isVisible()
        assert not window.action_map["Multi View"].isVisible()
        assert not any(s.isEnabled() for s in window._selection_shortcuts)
        selected = set(_ids(window))
        still_item = window.document_list.document_item(a.document_id)
        assert still_item is not None
        still_item.setSelected(True)  # reject mixed selection
        assert set(_ids(window)) == selected
        assert window.video_active
        assert window.central_stack.currentWidget() is panel
        window.open_video_paths((Path("a.mp4"), Path("b.avi"), Path("c.mp4")))
        assert set(_ids(window)) == selected
        assert len(window.video_sources) == 2
        panel.return_button.click()
        assert not window.video_active
        assert list(window.selected_documents) == [a]
        assert window.central_stack.currentWidget() is window.viewer
        assert window._shared_roi == roi
        assert window.viewer.current_roi_bounds() == roi
        # Dock reappearance/viewport resize can move the range, physical zoom persists.
        assert window.viewer.zoom_percent == pytest.approx(100.0, abs=1.0)
        assert not window.bottom_dock.isHidden()
        if composed:
            assert not window.named_review_coordinator.dock.isHidden()
            assert not window.named_review_coordinator.panel.record_button.isChecked()
            assert all(s.isEnabled() for s in window.central_stack._display_gain_shortcuts)
        assert window.action_map["Export Statistics CSV..."].isVisible()
        assert old_range
        qtbot.waitUntil(lambda: not panel.controller.busy, timeout=10000)
        # Typed rows still exist; selecting them via actual tree routes correctly.
        video_item = window.document_list.document_item(next(iter(selected)))
        assert video_item is not None
        window.document_list.clearSelection()
        video_item.setSelected(True)
        qtbot.waitUntil(lambda: panel.presentation is not None, timeout=10000)
        window.remove_selected()
        assert not window.video_active
        assert len(window.video_sources) == 1
        assert list(window.documents) == [a.document_id]
    finally:
        window.close()
        if window.video_panel is not None:
            qtbot.waitUntil(lambda: window.video_panel.controller.closed, timeout=10000)
        qtbot.waitUntil(lambda: not window.isVisible(), timeout=10000)


def test_composed_drop_and_close_during_native_request(qtbot, monkeypatch):
    from threading import Event

    window = MainWindow()
    qtbot.addWidget(window)
    compose_main_window_presentation(window)
    window.show()
    a = FIXTURE_DIR / "h264_long_gop.mp4"
    b = FIXTURE_DIR / "mjpeg.avi"
    window.document_list.paths_dropped.emit([a, b])
    panel = window.video_panel
    assert panel is not None
    qtbot.waitUntil(lambda: panel.presentation is not None, timeout=10000)
    assert window.quick_compare_controller.handle_image_drop([a, Path("still.png")])
    assert len(window.video_sources) == 2
    entered, unblock = Event(), Event()
    original = panel.controller._worker.decode

    def blocked(request, cancel):
        entered.set()
        assert unblock.wait(5)
        return original(request, cancel)

    monkeypatch.setattr(panel.controller._worker, "decode", blocked)
    try:
        panel.seek(10)
        assert entered.wait(5)
        window.close()
        assert not panel.controller.closed
        assert window.isVisible()
        assert panel.presentation is None
    finally:
        unblock.set()
        qtbot.waitUntil(lambda: panel.controller.closed, timeout=10000)
        qtbot.waitUntil(lambda: not window.isVisible(), timeout=10000)


def test_explicit_same_video_reopen_and_reject_three_registered(qtbot, tmp_path):
    import shutil

    paths = [tmp_path / name for name in ("a.mp4", "b.mp4", "c.mp4")]
    for path in paths:
        shutil.copyfile(FIXTURE_DIR / "h264_long_gop.mp4", path)
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    try:
        window.open_video_paths(paths[:2])
        panel = window.video_panel
        assert panel is not None
        qtbot.waitUntil(lambda: panel.presentation is not None, timeout=10000)
        old_epoch = panel._epoch
        window.open_video_paths(paths[:2])
        assert panel._epoch == old_epoch + 1
        qtbot.waitUntil(lambda: panel.presentation is not None, timeout=10000)
        window.open_video_paths(paths[1:])
        qtbot.waitUntil(lambda: panel.presentation is not None, timeout=10000)
        prior = set(_ids(window))
        third = next(key for key in window.video_sources if key not in prior)
        window.document_list.document_item(third).setSelected(True)
        assert set(_ids(window)) == prior
        assert len(window.video_sources) == 3
        assert len(panel.presentation.frames) == 2
    finally:
        window.close()
        if window.video_panel is not None:
            qtbot.waitUntil(lambda: window.video_panel.controller.closed, timeout=10000)
        qtbot.waitUntil(lambda: not window.isVisible(), timeout=10000)
