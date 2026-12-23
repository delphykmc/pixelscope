from __future__ import annotations

from pathlib import Path
from threading import Event
from time import monotonic, sleep

import pytest
from scripts.video_v01_fixtures import FIXTURE_DIR, FRAME_COUNT, HEIGHT, WIDTH, verify_truth

from pixelscope.app.video_playback_controller import (
    VideoOutcome,
    VideoPlaybackController,
    VideoRequest,
)
from pixelscope.io.video_index_reader import FrameUnavailableError
from pixelscope.io.video_playback_session import VideoPlaybackSession


def test_exact_pair_seek_and_bounded_cache() -> None:
    frame_bytes = WIDTH * HEIGHT * 3
    session = VideoPlaybackSession(
        (FIXTURE_DIR / "h264_long_gop.mp4", FIXTURE_DIR / "mjpeg.avi"),
        cache_bytes=2 * frame_bytes,
    )
    try:
        for index, offset in [(0, 2), (10, -2), (2, 1), (10, 0), (2, -2)]:
            presentation = session.read(index, offset)
            assert [frame.index for frame in presentation.frames] == [index, index + offset]
            for frame in presentation.frames:
                assert verify_truth(frame.payload.rgb, frame.index, WIDTH, HEIGHT)
            assert session.cache_bytes <= 2 * frame_bytes
        with pytest.raises(FrameUnavailableError, match="unavailable"):
            session.read(FRAME_COUNT - 1, 1)
    finally:
        session.close()
    assert session.cache_bytes == 0


def _poll_until(controller, predicate, timeout=5.0):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        outcome = controller.poll()
        if predicate(outcome):
            return outcome
        sleep(0.005)
    raise AssertionError("Playback controller did not settle")


def test_controller_latest_request_and_deferred_drain(monkeypatch) -> None:
    controller = VideoPlaybackController()
    entered, unblock = Event(), Event()
    calls = []
    closed = Event()

    def decode(request: VideoRequest, cancel: Event) -> VideoOutcome:
        calls.append((request, cancel))
        if len(calls) == 1:
            entered.set()
            assert unblock.wait(5)
        return VideoOutcome(request, None, "synthetic")

    def close_worker():
        closed.set()

    monkeypatch.setattr(controller._worker, "decode", decode)
    monkeypatch.setattr(controller._worker, "close", close_worker)
    try:
        first = VideoRequest(1, (Path("a.mp4"),), 1)
        second = VideoRequest(1, first.paths, 2)
        latest = VideoRequest(2, first.paths, 3)
        controller.request(first)
        assert entered.wait(5)
        controller.request(second)
        controller.request(latest)
        assert calls[0][1].is_set()
        assert len(calls) == 1
        unblock.set()
        outcome = _poll_until(controller, lambda value: value is not None)
        assert outcome.request is latest
        assert [request for request, _ in calls] == [first, latest]
    finally:
        unblock.set()
        controller.close()
        _poll_until(controller, lambda _: controller.closed)
    assert closed.is_set()


def test_close_does_not_publish_blocked_native_result(monkeypatch) -> None:
    controller = VideoPlaybackController()
    entered, unblock, released = Event(), Event(), Event()

    def decode(request, _cancel):
        entered.set()
        assert unblock.wait(5)
        return VideoOutcome(request, None, "late")

    monkeypatch.setattr(controller._worker, "decode", decode)
    monkeypatch.setattr(controller._worker, "close", released.set)
    try:
        controller.request(VideoRequest(1, (Path("a.mp4"),), 0))
        assert entered.wait(5)
        controller.close()
        assert not controller.closed and not released.is_set()
        assert controller.poll() is None
    finally:
        unblock.set()
        _poll_until(controller, lambda outcome: controller.closed and outcome is None)
    assert released.is_set()


def test_revision_cannot_rebind_after_failure_in_same_epoch(tmp_path) -> None:
    import shutil

    path = tmp_path / "a.mp4"
    shutil.copyfile(FIXTURE_DIR / "h264_long_gop.mp4", path)
    controller = VideoPlaybackController()

    def read(epoch, index):
        controller.request(VideoRequest(epoch, (path,), index))
        return _poll_until(controller, lambda outcome: outcome is not None)

    try:
        assert read(1, 0).presentation is not None
        assert read(1, 999).presentation is None  # reader closed; keep revision
        with path.open("ab") as handle:
            handle.write(b"revision-change")
        assert read(1, 0).error == "VideoSourceChangedError"
        assert read(1, 1).error == "VideoSourceChangedError"
        assert read(2, 0).presentation is not None  # explicit reselection
    finally:
        controller.close()
        _poll_until(controller, lambda _: controller.closed)
