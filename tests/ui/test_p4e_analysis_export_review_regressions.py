from __future__ import annotations

from pathlib import Path
from threading import Event

import cv2
import numpy as np
from PySide6.QtCore import QSettings

from pixelscope.app.bootstrap import (
    compose_main_window_presentation as _compose_main_window_presentation,
)
from pixelscope.app.main_window import MainWindow
from pixelscope.core.image_document import ImageDocument


def _window(qtbot: object) -> MainWindow:
    QSettings().clear()
    window = MainWindow()
    qtbot.addWidget(window)  # type: ignore[attr-defined]
    _compose_main_window_presentation(window)
    return window


def _seed_statistics_table(qtbot: object, window: MainWindow) -> None:
    document = ImageDocument.from_array(np.full((4, 4), 7, dtype=np.uint8), "sample.png")
    window.add_document(document, select=False)
    window._select_document_ids([document.document_id])
    panel = window.comparison_analysis_panel
    qtbot.waitUntil(  # type: ignore[attr-defined]
        lambda: panel.get_current_analysis_token() is not None
        and panel.get_current_analysis_token() == panel.get_presented_analysis_token(),
        timeout=5000,
    )


def _seed_difference_documents(
    window: MainWindow,
    tmp_path: Path,
    count: int,
) -> tuple[ImageDocument, ...]:
    documents = tuple(
        ImageDocument.from_array(
            np.full((4, 4), index * 10, dtype=np.uint8),
            f"image-{index}.png",
            source_path=tmp_path / f"image-{index}.png",
        )
        for index in range(count)
    )
    for document in documents:
        window.add_document(document, select=False)
    window._select_document_ids([document.document_id for document in documents])
    return documents


def _calculate_difference(qtbot: object, window: MainWindow) -> None:
    window.difference_panel.calculate_difference()
    qtbot.waitUntil(  # type: ignore[attr-defined]
        lambda: window._difference_document is not None
        and window._difference_source_ids is not None
        and window.difference_panel._worker is None
        and window.difference_panel._preview_worker is None,
        timeout=5000,
    )
    window.analysis_export_controller.refresh_actions()


def _read_png_as_preview(path: Path) -> np.ndarray:
    decoded = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    assert decoded is not None
    if decoded.ndim == 3 and decoded.shape[2] == 3:
        return cv2.cvtColor(decoded, cv2.COLOR_BGR2RGB)
    if decoded.ndim == 3 and decoded.shape[2] == 4:
        return cv2.cvtColor(decoded, cv2.COLOR_BGRA2RGBA)
    return decoded


def test_difference_export_disarms_when_panel_pair_diverges_from_active_result(
    qtbot: object,
    tmp_path: Path,
    monkeypatch: object,
) -> None:
    window = _window(qtbot)
    controller = window.analysis_export_controller
    documents = _seed_difference_documents(window, tmp_path, 4)
    _calculate_difference(qtbot, window)

    active_document = window._difference_document
    active_source_ids = window._difference_source_ids
    assert active_document is not None
    assert active_source_ids is not None
    assert active_document.preview is not None
    initial_preview = active_document.preview.copy()
    assert controller.difference_action.isEnabled()

    panel = window.difference_panel
    third_index = panel.a_selector.findData(documents[2].document_id)
    fourth_index = panel.b_selector.findData(documents[3].document_id)
    assert third_index >= 0
    assert fourth_index >= 0
    panel.a_selector.setCurrentIndex(third_index)
    panel.b_selector.setCurrentIndex(fourth_index)
    qtbot.waitUntil(  # type: ignore[attr-defined]
        lambda: not controller.difference_action.isEnabled(),
        timeout=2000,
    )

    panel.mode.setCurrentText("Mask")
    panel.threshold.setValue(5)

    def forbidden_dialog(*_args: object, **_kwargs: object) -> tuple[str, str]:
        raise AssertionError("stale active Difference must not reach the export dialog")

    monkeypatch.setattr(  # type: ignore[attr-defined]
        "pixelscope.ui.analysis_export.QFileDialog.getSaveFileName",
        forbidden_dialog,
    )
    controller.export_difference_image()

    assert controller._difference_preview() is None
    assert window._difference_document is active_document
    assert window._difference_source_ids == active_source_ids
    assert "No current Difference image to export" in window.statusBar().currentMessage()

    first_index = panel.a_selector.findData(documents[0].document_id)
    second_index = panel.b_selector.findData(documents[1].document_id)
    assert first_index >= 0
    assert second_index >= 0
    panel.a_selector.setCurrentIndex(first_index)
    panel.b_selector.setCurrentIndex(second_index)
    controller.refresh_actions()

    # Returning to the active pair does not make an old presentation exportable.
    # The active document still contains the original Absolute/gain-1 preview while
    # the mutable controls now describe Mask/threshold-5.
    assert np.array_equal(active_document.preview, initial_preview)
    assert not controller.difference_action.isEnabled()
    assert controller._difference_preview() is None
    controller.export_difference_image()
    assert "No current Difference image to export" in window.statusBar().currentMessage()

    # A real display update over the already-cached A/B map settles the current
    # presentation without invoking Difference Calculate. Export may then consume it.
    panel.threshold.setValue(6)
    qtbot.waitUntil(  # type: ignore[attr-defined]
        lambda: not panel._display_timer.isActive() and panel._preview_worker is None,
        timeout=5000,
    )
    controller.refresh_actions()
    assert controller.difference_action.isEnabled()
    assert active_document.preview is not None
    settled_preview = active_document.preview.copy()
    assert not np.array_equal(settled_preview, initial_preview)

    monkeypatch.setattr(  # type: ignore[attr-defined]
        "pixelscope.ui.analysis_export._export_timestamp",
        lambda: "20260815-004500-123",
    )
    monkeypatch.setattr(  # type: ignore[attr-defined]
        window,
        "_export_dialog_directory",
        lambda: str(tmp_path),
    )
    observed: list[str] = []

    def accept_default(
        _parent: object,
        _title: str,
        initial: str,
        _file_filter: str,
    ) -> tuple[str, str]:
        observed.append(initial)
        return initial, "PNG (*.png)"

    monkeypatch.setattr(  # type: ignore[attr-defined]
        "pixelscope.ui.analysis_export.QFileDialog.getSaveFileName",
        accept_default,
    )
    controller.export_difference_image()
    qtbot.waitUntil(  # type: ignore[attr-defined]
        lambda: controller._difference_worker is None and bool(observed),
        timeout=5000,
    )

    target = Path(observed[0])
    assert target.name == ("pixelscope_difference_gray_mask_thr-6code_20260815-004500-123.png")
    assert target.is_file()
    np.testing.assert_array_equal(_read_png_as_preview(target), settled_preview)


def test_statistics_toolbar_and_file_menu_share_timestamped_export_path(
    qtbot: object,
    tmp_path: Path,
    monkeypatch: object,
) -> None:
    window = _window(qtbot)
    controller = window.analysis_export_controller
    _seed_statistics_table(qtbot, window)
    controller.refresh_actions()
    assert controller.statistics_action.isEnabled()
    assert window.export_toolbar_action.isEnabled()

    monkeypatch.setattr(  # type: ignore[attr-defined]
        "pixelscope.ui.analysis_export._export_timestamp",
        lambda: "20260814-235500-123",
    )
    monkeypatch.setattr(  # type: ignore[attr-defined]
        window,
        "_export_dialog_directory",
        lambda: str(tmp_path),
    )
    observed: list[tuple[str, str]] = []

    def capture(
        _parent: object,
        title: str,
        initial: str,
        _file_filter: str,
    ) -> tuple[str, str]:
        observed.append((title, initial))
        return "", "CSV (*.csv)"

    monkeypatch.setattr(  # type: ignore[attr-defined]
        "pixelscope.ui.analysis_export.QFileDialog.getSaveFileName",
        capture,
    )

    controller.statistics_action.trigger()
    window.export_toolbar_action.trigger()

    expected = str(tmp_path / "pixelscope_statistics_20260814-235500-123.csv")
    assert observed == [
        ("Export Statistics", expected),
        ("Export Statistics", expected),
    ]


def test_running_difference_export_can_close_and_recreate_main_window(
    qtbot: object,
    tmp_path: Path,
    monkeypatch: object,
) -> None:
    window = _window(qtbot)
    controller = window.analysis_export_controller
    _seed_difference_documents(window, tmp_path, 2)
    _calculate_difference(qtbot, window)
    assert controller.difference_action.isEnabled()

    target = tmp_path / "slow-difference.png"
    monkeypatch.setattr(  # type: ignore[attr-defined]
        "pixelscope.ui.analysis_export.QFileDialog.getSaveFileName",
        lambda *_args, **_kwargs: (str(target), "PNG (*.png)"),
    )
    started = Event()
    release = Event()

    def delayed_write(path: Path, preview: np.ndarray) -> Path:
        del preview
        started.set()
        release.wait(timeout=5.0)
        return path

    monkeypatch.setattr(  # type: ignore[attr-defined]
        "pixelscope.ui.analysis_export.write_difference_png",
        delayed_write,
    )

    controller.export_difference_image()
    qtbot.waitUntil(started.is_set, timeout=5000)  # type: ignore[attr-defined]
    worker = controller._difference_worker
    assert worker is not None

    try:
        window.close()
        assert controller._shutting_down
        assert worker.is_cancelled

        replacement = _window(qtbot)
        assert not replacement.analysis_export_controller._shutting_down
        replacement.analysis_export_controller.refresh_actions()
    finally:
        release.set()

    qtbot.waitUntil(  # type: ignore[attr-defined]
        lambda: controller._difference_worker is None,
        timeout=5000,
    )
