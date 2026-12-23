from __future__ import annotations

from PySide6.QtCore import QPointF
from scripts.video_v01_fixtures import FIXTURE_DIR, HEIGHT, WIDTH, verify_truth

from pixelscope.core.roi import RoiBounds
from pixelscope.ui.video_playback_panel import VideoPlaybackPanel


def test_video_panel_seek_pair_roi_view_and_drain(qtbot) -> None:
    panel = VideoPlaybackPanel()
    qtbot.addWidget(panel)
    panel.resize(1000, 650)
    panel.show()
    try:
        panel.open_paths((FIXTURE_DIR / "h264_long_gop.mp4", FIXTURE_DIR / "mjpeg.avi"))
        qtbot.waitUntil(lambda: panel.presentation is not None, timeout=10000)
        assert not panel.play_button.isEnabled()
        panel.confirm.setChecked(True)
        assert panel.play_button.isEnabled()
        panel.zoom_100()
        old_roi = RoiBounds(40, 50, 60, 70)
        # Exercise the actual viewport's ROI gesture signal, not the panel setter.
        panel.viewers[0].view_box.roi_dragged.emit((QPointF(40, 50), QPointF(100, 120)), True)
        assert panel.viewers[1].current_roi_bounds() == old_roi
        prior_range = panel.viewers[0].view_box.viewRange()
        panel.offset_spin.setValue(2)
        panel.seek(5)
        qtbot.waitUntil(
            lambda: panel.presentation is not None and panel.presentation.reference_index == 5,
            timeout=10000,
        )
        pair = panel.presentation
        assert [frame.index for frame in pair.frames] == [5, 7]
        assert panel.viewers[0].document is not None
        assert panel.viewers[1].document is not None
        assert verify_truth(panel.viewers[0].document.source, 5, WIDTH, HEIGHT)
        assert verify_truth(panel.viewers[1].document.source, 7, WIDTH, HEIGHT)
        assert panel.viewers[0].current_roi_bounds() == old_roi
        assert panel.viewers[1].current_roi_bounds() == old_roi
        assert panel.viewers[0].view_box.viewRange() == prior_range
        panel.toggle_play()
        qtbot.waitUntil(
            lambda: panel.presentation is not None and panel.presentation.reference_index > 5,
            timeout=10000,
        )
        panel.toggle_play()
        qtbot.waitUntil(lambda: not panel.controller.busy, timeout=10000)
        panel.seek(999)
        qtbot.waitUntil(lambda: not panel.controller.busy, timeout=10000)
        assert panel.presentation is None
        assert all(viewer.document is None for viewer in panel.viewers)
    finally:
        panel.shutdown()
        qtbot.waitUntil(lambda: panel.controller.closed, timeout=10000)


def test_single_video_replacement_and_deactivate_reopen(qtbot) -> None:
    panel = VideoPlaybackPanel()
    qtbot.addWidget(panel)
    panel.show()
    a, b = FIXTURE_DIR / "h264_long_gop.mp4", FIXTURE_DIR / "mjpeg.avi"
    try:
        panel.open_paths((a,))
        panel.seek(20)
        panel.open_paths((b,))
        qtbot.waitUntil(lambda: panel.presentation is not None, timeout=10000)
        assert panel.presentation.frames[0].payload.source.path == b.resolve()
        assert panel.presentation.reference_index == 0
        assert len(panel.presentation.frames) == 1
        assert panel.play_button.isEnabled()
        panel.toggle_play()
        qtbot.waitUntil(
            lambda: panel.presentation is not None and panel.presentation.reference_index > 0,
            timeout=10000,
        )
        panel.deactivate()
        assert panel.presentation is None
        qtbot.waitUntil(lambda: not panel.controller.busy, timeout=10000)
        panel.open_paths((a, b))
        qtbot.waitUntil(lambda: panel.presentation is not None, timeout=10000)
        assert len(panel.presentation.frames) == 2
        assert not panel.play_button.isEnabled()
        panel.confirm.setChecked(True)
        assert "index sync" in panel.status.text()
        panel.confirm.setChecked(False)
        assert "decoded ordinal" in panel.status.text()
        assert not panel.play_button.isEnabled()
    finally:
        panel.shutdown()
        qtbot.waitUntil(lambda: panel.controller.closed, timeout=10000)


def test_uncheck_while_playing_freezes_and_revalidates(qtbot) -> None:
    panel = VideoPlaybackPanel()
    qtbot.addWidget(panel)
    panel.show()
    try:
        panel.open_paths((FIXTURE_DIR / "h264_long_gop.mp4", FIXTURE_DIR / "mjpeg.avi"))
        qtbot.waitUntil(lambda: panel.presentation is not None, timeout=10000)
        panel.confirm.setChecked(True)
        panel.toggle_play()
        qtbot.waitUntil(
            lambda: panel.presentation is not None and panel.presentation.reference_index > 0,
            timeout=10000,
        )
        last = panel.presentation.reference_index
        panel.confirm.setChecked(False)
        assert "index sync" not in panel.status.text()
        qtbot.waitUntil(lambda: not panel.controller.busy, timeout=10000)
        assert panel.presentation.reference_index == last
        assert "decoded ordinal" in panel.status.text()
        assert not panel.play_button.isEnabled()
    finally:
        panel.shutdown()
        qtbot.waitUntil(lambda: panel.controller.closed, timeout=10000)


def test_slider_drag_keeps_thumb_during_pending_publication(qtbot) -> None:
    panel = VideoPlaybackPanel()
    qtbot.addWidget(panel)
    panel.show()
    try:
        panel.open_paths((FIXTURE_DIR / "mjpeg.avi",))
        qtbot.waitUntil(lambda: panel.presentation is not None, timeout=10000)
        panel.seek(5)
        panel.timeline.setSliderDown(True)
        panel.timeline.setSliderPosition(20)
        qtbot.waitUntil(lambda: not panel.controller.busy, timeout=10000)
        assert panel.presentation.reference_index == 5
        assert panel.timeline.sliderPosition() == 20
        panel.timeline.setSliderPosition(25)
        assert not panel.controller.busy
        panel.timeline.setSliderDown(False)
        qtbot.waitUntil(lambda: not panel.controller.busy, timeout=10000)
        assert panel.presentation.reference_index == 25
    finally:
        panel.shutdown()
        qtbot.waitUntil(lambda: panel.controller.closed, timeout=10000)
