"""Owner-local Qt lifecycle tests; no D3D11 or native DLL required."""
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import Qt

from pixelscope.app.main_window import MainWindow
from pixelscope.app.path_preparation import path_preparation
from pixelscope.app.registration_controller import install_large_folder_registration
from pixelscope.video import Command, Completion, Outcome, Request, State, VideoError
from pixelscope.video.runtime import Runtime
from pixelscope.video.session import Session

pytestmark = pytest.mark.usefixtures("isolated_qsettings")


def test_video_action_opt_in_and_missing_runtime(qtbot, monkeypatch):
    monkeypatch.delenv("PIXELSCOPE_VIDEO_RUNTIME_DIR", raising=False)
    monkeypatch.delenv("PIXELSCOPE_FFMPEG_ARCHIVE", raising=False)
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    assert window._video_viewer is None
    window.action_map["Open Videos..."].trigger()
    viewer = window._video_viewer
    assert viewer is not None
    viewer.open_paths(("C:\\test.mp4",), 1)
    assert "PIXELSCOPE_VIDEO_RUNTIME_DIR" in viewer.status.text()
    assert not window.documents
    window.open_videos()
    assert window._video_viewer is viewer
    viewer.close()
    assert window._video_viewer is None
    window.open_videos()
    assert window._video_viewer is not None
    assert window._video_viewer is not viewer
    window._video_viewer.close()


def test_rejected_main_close_preserves_video_and_existing_filters(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    install_large_folder_registration(window)
    path_preparation(window)
    window.show()
    window.open_videos()
    viewer = window._video_viewer
    assert viewer is not None
    review = Mock()
    review.confirm_close.return_value = False
    window.named_review_coordinator = review
    try:
        assert not window.close()
        assert window._video_viewer is viewer and viewer.isVisible()
        assert not window._close_confirmed
        review.confirm_close.return_value = True
        window.close()
        qtbot.waitUntil(lambda: not window.isVisible())
        assert window._video_viewer is None
        assert review.confirm_close.call_count == 2
        review.shutdown.assert_called_once()
    finally:
        review.confirm_close.return_value = True
        window.close()


def test_runtime_hash_detail_is_visible(qtbot, monkeypatch):
    monkeypatch.setenv("PIXELSCOPE_VIDEO_RUNTIME_DIR", "C:\\runtime")
    monkeypatch.setenv("PIXELSCOPE_FFMPEG_ARCHIVE", "C:\\sdk.zip")
    window = MainWindow()
    qtbot.addWidget(window)
    window.open_videos()
    viewer = window._video_viewer
    assert viewer is not None

    def load(_directory, _archive):
        raise VideoError("RUNTIME_DLL_HASH_MISMATCH", "expected=c2e01708, actual=ece410ff")

    viewer._loader = load
    viewer.open_paths(("C:\\test.mp4",), 1)
    qtbot.waitUntil(lambda: "actual=ece410ff" in viewer.status.text())
    assert "RUNTIME_DLL_HASH_MISMATCH" in viewer.status.text()
    assert "expected=c2e01708" in viewer.status.text()
    assert not viewer.progress.isVisible()
    assert viewer._playback is None
    viewer.close()


def test_main_close_during_runtime_preparation_never_creates_session(qtbot, monkeypatch):
    monkeypatch.setenv("PIXELSCOPE_VIDEO_RUNTIME_DIR", "C:\\runtime")
    monkeypatch.setenv("PIXELSCOPE_FFMPEG_ARCHIVE", "C:\\sdk.zip")
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    window.open_videos()
    viewer = window._video_viewer
    assert viewer is not None
    started, release = Event(), Event()
    runtime = Mock(spec=Runtime)

    def load(_directory, _archive):
        started.set()
        assert release.wait(5)
        return runtime

    viewer._loader = load
    try:
        viewer.open_paths(("C:\\test.mp4",), 1)
        qtbot.waitUntil(started.is_set)
        assert not window.close()
        assert window.isVisible() and viewer.isVisible()
        assert not window.close()
        release.set()
        qtbot.waitUntil(lambda: not window.isVisible())
        assert window._video_viewer is None
        runtime.create_session.assert_not_called()
    finally:
        release.set()


def test_closing_active_open_preserves_surface_until_destroy(qtbot, monkeypatch):
    monkeypatch.setenv("PIXELSCOPE_VIDEO_RUNTIME_DIR", "C:\\runtime")
    monkeypatch.setenv("PIXELSCOPE_FFMPEG_ARCHIVE", "C:\\sdk.zip")
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    window.open_videos()
    viewer = window._video_viewer
    assert viewer is not None
    runtime = Mock(spec=Runtime)
    session = Mock(spec=Session)
    runtime.create_session.return_value = session
    request = Request(1, 1, 1, Command.OPEN)
    session.open.return_value = request
    session.poll.return_value = ()
    session.try_destroy.return_value = False
    session.snapshot.return_value = SimpleNamespace(
        state=State.OPENING,
        width=0,
        height=0,
        expected_sets=None,
        position=None,
        fps=0.0,
        play_presented=0,
        play_dropped=0,
    )
    viewer._runtime = runtime
    try:
        viewer.open_paths(("C:\\test.mp4",), 1)
        surface = viewer.viewport.surface
        handle = int(surface.winId())
        assert handle != 0
        assert not window.close()
        assert window.isVisible() and not surface.isVisible()
        assert int(surface.winId()) == handle
        session.request_shutdown.assert_called_once()
        session.poll.return_value = (Completion(request, Outcome.CANCELLED, None),)
        session.try_destroy.return_value = True
        qtbot.waitUntil(lambda: not window.isVisible())
        assert window._video_viewer is None
    finally:
        session.try_destroy.return_value = True


def test_failed_open_hides_surface_until_destroy_then_reports_metadata(qtbot, monkeypatch):
    from pixelscope.ui import video_viewer

    monkeypatch.setenv("PIXELSCOPE_VIDEO_RUNTIME_DIR", "C:\\runtime")
    monkeypatch.setenv("PIXELSCOPE_FFMPEG_ARCHIVE", "C:\\sdk.zip")
    inspect = Mock(return_value="Source 1: INSUFFICIENT_CLIP_DURATION")
    monkeypatch.setattr(video_viewer, "inspect_rejected_sources", inspect)
    viewer = video_viewer.VideoViewer()
    # qtbot owns teardown for standalone viewers; production close still deletes.
    viewer.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
    qtbot.addWidget(viewer)
    viewer.show()
    runtime = Mock(spec=Runtime)
    session = Mock(spec=Session)
    runtime.create_session.return_value = session
    request = Request(1, 1, 1, Command.OPEN)
    session.open.return_value = request
    session.poll.side_effect = [
        (Completion(request, Outcome.FAILED, "METADATA_PREFLIGHT_REJECTED"),)
    ]
    session.try_destroy.return_value = False
    viewer._runtime = runtime
    try:
        viewer.open_paths(("C:\\test.mp4",), 60)
        viewer._timer.stop()
        old = viewer.viewport.surface
        handle = int(old.winId())
        viewer._tick()
        assert not old.isVisible()
        assert viewer.viewport.surface is old and int(old.winId()) == handle
        assert not viewer.progress.isVisible()
        assert not viewer.open_button.isEnabled()
        assert "Releasing native session" in viewer.status.text()
        inspect.assert_not_called()
        session.poll.side_effect = None
        session.poll.return_value = ()
        session.try_destroy.return_value = True
        viewer._tick()
        assert viewer.viewport.surface is not old
        qtbot.waitUntil(lambda: viewer._diagnostic_future.done())
        viewer._tick()
        assert viewer.open_button.isEnabled()
        assert "INSUFFICIENT_CLIP_DURATION" in viewer.status.text()
        inspect.assert_called_once()
    finally:
        session.poll.side_effect = None
        session.poll.return_value = ()
        session.try_destroy.return_value = True
        viewer.close()
        if viewer._playback is not None or viewer._diagnostic_future is not None:
            viewer._tick()


def test_full_clip_default_and_multi_requires_prefix(qtbot):
    from pixelscope.ui.video_viewer import VideoViewer

    viewer = VideoViewer()
    # qtbot owns teardown for standalone viewers; production close still deletes.
    viewer.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
    qtbot.addWidget(viewer)
    assert viewer.prefix.value() == 0
    assert viewer.prefix.specialValueText() == "Full clip"
    viewer.open_paths(("C:\\a.mp4", "C:\\b.mp4"), 0)
    assert "Full clip is single-source only" in viewer.status.text()
    assert viewer._future is None
    assert viewer._playback is None
    assert viewer.open_button.isEnabled()
    viewer.close()


def test_tick_access_violation_quarantines_surface_and_stops_timer(qtbot, monkeypatch):
    from pixelscope.ui.video_viewer import VideoViewer

    monkeypatch.setenv("PIXELSCOPE_VIDEO_RUNTIME_DIR", "C:\\runtime")
    monkeypatch.setenv("PIXELSCOPE_FFMPEG_ARCHIVE", "C:\\sdk.zip")
    viewer = VideoViewer()
    # qtbot owns teardown for standalone viewers; production close still deletes.
    viewer.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
    qtbot.addWidget(viewer)
    viewer.show()
    runtime = Mock(spec=Runtime)
    session = Mock(spec=Session)
    runtime.create_session.return_value = session
    session.open.return_value = Request(1, 1, 1, Command.OPEN)
    session.poll.side_effect = OSError("access violation 0x123")
    viewer._runtime = runtime
    try:
        viewer.open_paths(("C:\\test.mp4",), 1)
        surface = viewer.viewport.surface
        hwnd = int(surface.winId())
        viewer._tick()
        assert viewer._playback.faulted
        assert not viewer._timer.isActive()
        assert not surface.isVisible()
        assert viewer.viewport.surface is surface and int(surface.winId()) == hwnd
        assert not viewer.open_button.isEnabled()
        assert not viewer.play_button.isEnabled()
        assert "polling disabled" in viewer.status.text()
        assert "0x123" not in viewer.status.text()
        for _ in range(10):
            viewer._tick()
            viewer.close_videos()
        session.poll.assert_called_once()
        session.request_shutdown.assert_not_called()
        session.try_destroy.assert_not_called()
        assert not viewer.close()
    finally:
        # Only a fake Session exists in this test. Simulate process teardown
        # without teaching the production path to release an untrusted HWND.
        viewer._playback = None
        viewer.close()


def test_full_clip_reports_trimmed_count_and_slider_extent(qtbot):
    from pixelscope.ui.video_viewer import VideoViewer
    from pixelscope.video.playback import Playback

    viewer = VideoViewer()
    # qtbot owns teardown for standalone viewers; production close still deletes.
    viewer.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
    qtbot.addWidget(viewer)
    playback = Playback(Mock(spec=Session))
    playback.snapshot = SimpleNamespace(
        state=State.READY,
        expected_sets=488,
        container_sets=489,
        indexed_sets=488,
        position=None,
        renderer_attached=True,
        fps=30.0,
        play_sets=0,
        play_presented=0,
        play_dropped=0,
        queue_peak_sets=0,
        play_wall_s=0,
    )
    viewer._playback = playback
    try:
        viewer._refresh()
        assert viewer.timeline.maximum() == 487
        assert "Container 489, playable 488" in viewer.position.text()
        assert "1 excluded by presentation timeline" in viewer.position.text()
        playback.snapshot.indexed_sets = 1
        viewer._refresh()
        assert viewer.timeline.maximum() == 487
        assert "estimated playable 488 (EOF pending)" in viewer.position.text()
        assert "excluded by presentation timeline" not in viewer.position.text()
    finally:
        viewer._playback = None
        viewer.close()


def test_distinct_video_source_order_and_alignment_label(qtbot, monkeypatch):
    from concurrent.futures import Future

    from pixelscope.ui.video_viewer import VideoViewer

    monkeypatch.setenv("PIXELSCOPE_VIDEO_RUNTIME_DIR", "C:\\runtime")
    monkeypatch.setenv("PIXELSCOPE_FFMPEG_ARCHIVE", "C:\\sdk.zip")
    viewer = VideoViewer()
    viewer.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
    qtbot.addWidget(viewer)
    viewer.show()
    pending = Future()
    monkeypatch.setattr(viewer._executor, "submit", Mock(return_value=pending))
    paths = ("C:\\a\\same.mp4", "D:\\b\\same.mp4", "D:\\c\\third.mp4")
    try:
        viewer.open_paths(paths, 10)
        assert viewer._paths == paths
        assert "Each source starts at its first frame" in viewer.sources.text()
        assert "no content alignment" in viewer.sources.text()
        assert "Top left: same.mp4 | Top right: same.mp4 | Bottom left: third.mp4" in (
            viewer.sources.text()
        )
        for path in paths:
            assert path in viewer.sources.toolTip()
        viewer.close_videos()
        viewer._tick()
        assert not viewer.sources.toolTip()
        assert viewer.open_button.isEnabled()
    finally:
        pending.cancel()
        viewer.close()


def test_manual_alignment_open_and_common_frame_label(qtbot, monkeypatch):
    from concurrent.futures import Future

    from pixelscope.ui.video_viewer import VideoViewer
    from pixelscope.video.playback import Playback

    monkeypatch.setenv("PIXELSCOPE_VIDEO_RUNTIME_DIR", "C:\\runtime")
    monkeypatch.setenv("PIXELSCOPE_FFMPEG_ARCHIVE", "C:\\sdk.zip")
    viewer = VideoViewer()
    viewer.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
    qtbot.addWidget(viewer)
    pending = Future()
    monkeypatch.setattr(viewer._executor, "submit", Mock(return_value=pending))
    paths = ("C:\\a.mp4", "C:\\b.mp4", "C:\\c.mp4")
    try:
        viewer.open_paths(paths, 3, (0, 301, 0))
        assert viewer._future is None
        viewer.open_paths(paths, 3, (0, 3, -2))
        assert viewer._frame_offsets == (0, 3, -2)
        assert "Manual alignment" in viewer.sources.text()
        viewer.close_videos()
        viewer._tick()
        playback = Playback(Mock(spec=Session))
        playback.snapshot = SimpleNamespace(
            state=State.PAUSED,
            expected_sets=58,
            indexed_sets=58,
            position=7,
            container_sets=None,
            alignment_starts=(2, 5, 0),
            renderer_attached=True,
            fps=30.0,
            play_sets=0,
            play_presented=0,
            play_dropped=0,
            queue_peak_sets=0,
            play_wall_s=0,
        )
        viewer._playback = playback
        viewer._refresh()
        assert viewer.timeline.maximum() == 57
        assert "source frames 10/13/8" in viewer.position.text()
    finally:
        pending.cancel()
        viewer._playback = None
        viewer.close()


def test_viewer_open_phases_and_measured_seek_progress(qtbot, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from pixelscope.ui import video_viewer
    from pixelscope.ui.video_viewer import VideoViewer
    from pixelscope.video.playback import Playback

    now = [10.0]
    monkeypatch.setattr(video_viewer, "perf_counter", lambda: now[0])
    viewer = VideoViewer()
    viewer.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
    qtbot.addWidget(viewer)
    viewer.resize(850, 600)
    viewer.show()
    viewer._paths = ("a.mp4", "b.mp4")
    viewer._seconds = 10
    playback = Playback(Mock(spec=Session), prime_first_frame=True)
    viewer._playback = playback

    def geometry():
        viewer.centralWidget().layout().activate()
        QApplication.processEvents()
        return (
            viewer.size(),
            viewer.viewport.geometry(),
            viewer.viewport.surface.geometry(),
            viewer.timeline.geometry(),
            viewer.status.geometry(),
        )

    try:
        baseline = geometry()
        viewer._refresh()
        assert viewer.progress.isVisible()
        assert geometry() == baseline
        assert "Opening 2 streams" in viewer.status.text()
        assert not viewer.play_button.isEnabled()
        playback.snapshot = SimpleNamespace(
            state=State.READY,
            expected_sets=300,
            indexed_sets=1,
            position=None,
            container_sets=None,
            renderer_attached=True,
            fps=30.0,
            play_sets=0,
            play_presented=0,
            play_dropped=0,
            queue_peak_sets=0,
            play_wall_s=0,
        )
        playback.priming = True
        playback.seek_target = 0
        viewer._refresh()
        assert viewer.progress.isVisible()
        assert "Presenting first frame set" in viewer.status.text()
        assert not viewer.play_button.isEnabled()
        assert geometry() == baseline
        playback.priming = False
        playback.seek_target = None
        playback.snapshot.state = State.PAUSED
        playback.snapshot.position = 0
        viewer._refresh()
        assert viewer.play_button.isEnabled()
        assert not viewer.progress.isVisible()

        assert geometry() == baseline
        previous_status = viewer.status.text()
        # Cached frame steps and even a short step at the index frontier must
        # neither flash an indeterminate bar nor move the video surface.
        for ordinal in (1, 2, 1, 2):
            playback.seek_target = ordinal
            playback.snapshot.state = State.SEEKING
            viewer._refresh()
            now[0] += 0.1
            viewer._refresh()
            assert not viewer.progress.isVisible()
            assert viewer.status.text() == previous_status
            assert geometry() == baseline
            playback.seek_target = None
            playback.snapshot.state = State.PAUSED
            playback.snapshot.position = ordinal
            playback.snapshot.indexed_sets = max(playback.snapshot.indexed_sets, ordinal + 1)
            playback.last_seek_ms = 100
            playback.last_seek_kind = "next, indexed"
            viewer._refresh()
            previous_status = viewer.status.text()
            assert geometry() == baseline

        # A genuinely slow cold seek gives measured progress in the same slot.
        playback.seek_target = 249
        playback.snapshot.state = State.SEEKING
        playback.snapshot.indexed_sets = 50
        viewer._refresh()
        assert not viewer.progress.isVisible()
        now[0] += 0.3
        viewer._refresh()
        assert viewer.progress.isVisible()
        assert viewer.progress.maximum() == 250
        assert viewer.progress.value() == 50
        assert "Seeking to frame 250" in viewer.status.text()
        assert geometry() == baseline
        playback.snapshot.indexed_sets = 250
        viewer._refresh()
        assert viewer.progress.maximum() == 0  # waiting for accepted presentation
        assert geometry() == baseline

        playback.seek_target = None
        playback.snapshot.state = State.PAUSED
        playback.snapshot.position = 249
        playback.snapshot.indexed_sets = 300
        playback.snapshot.container_sets = 301
        playback.last_seek_ms = 500
        playback.last_seek_kind = "jump, unverified"
        viewer._runtime_ms = 5000
        playback.open_ms = 1000
        playback.first_frame_ms = 1100
        playback.first_present_ms = 50
        viewer._refresh()
        assert not viewer.progress.isVisible()
        assert "seek 500 ms" in viewer.status.text()
        assert "seek 500 ms" in viewer.status.toolTip()
        assert "excluded by presentation timeline" in viewer.position.toolTip()
        assert geometry() == baseline

        # A slow already-indexed seek still gives useful waiting feedback.
        playback.seek_target = 100
        playback.snapshot.state = State.SEEKING
        viewer._refresh()
        assert not viewer.progress.isVisible()
        now[0] += 0.3
        viewer._refresh()
        assert viewer.progress.isVisible()
        assert viewer.progress.maximum() == 0
        assert geometry() == baseline

        viewer._error = "RUNTIME_DLL_HASH_MISMATCH"
        viewer._diagnostic_detail = "\n".join(["Long diagnostic detail"] * 10)
        viewer._refresh()
        assert not viewer.progress.isVisible()
        assert "Long diagnostic detail" in viewer.status.toolTip()
        assert geometry() == baseline
    finally:
        viewer._playback = None
        viewer.close()
