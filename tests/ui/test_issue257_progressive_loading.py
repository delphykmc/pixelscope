"""Actual Qt/worker integration with deterministic synthetic I/O gates."""
from __future__ import annotations

from pathlib import Path
from threading import Event, get_ident

import cv2
import numpy as np
import pytest
from PySide6.QtCore import Qt, QTimer

from pixelscope.app.bootstrap import compose_main_window_presentation
from pixelscope.app.main_window import MainWindow
from pixelscope.core.performance_settings import PerformanceSettings
from pixelscope.io.path_discovery import ImageInput
from pixelscope.workers import image_load_worker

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
