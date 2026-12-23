from __future__ import annotations

from pathlib import Path
from threading import Event

import cv2
import numpy as np
import pytest

from pixelscope.core.cancellation import CooperativeCancellation, cancellation_scope
from pixelscope.io.video_decoder import (
    OpenCVVideoDecoder,
    VideoDecodeError,
    VideoSourceChangedError,
    VideoSourceRevision,
)
from pixelscope.io.video_index_reader import SequentialIndexReader


class FakeCapture:
    def __init__(self) -> None:
        self.opened = True
        self.rotation_control = True
        self.releases = 0
        self.set_calls: list[tuple[int, float]] = []
        self.frames: list[tuple[bool, np.ndarray | None]] = []

    def isOpened(self) -> bool:
        return self.opened

    def getBackendName(self) -> str:
        return "FFMPEG"

    def set(self, prop: int, value: float) -> bool:
        self.set_calls.append((prop, value))
        return self.rotation_control

    def get(self, prop: int) -> float:
        return 0.0 if prop == cv2.CAP_PROP_ORIENTATION_AUTO else float("nan")

    def read(self) -> tuple[bool, np.ndarray | None]:
        return self.frames.pop(0)

    def release(self) -> None:
        self.releases += 1


@pytest.fixture
def capture(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    file = tmp_path / "fake.mp4"
    file.write_bytes(b"synthetic")
    source = VideoSourceRevision.capture(file)
    fake = FakeCapture()
    monkeypatch.setattr(cv2, "VideoCapture", lambda *_: fake)
    return fake, source


def test_open_failure_releases(capture) -> None:
    fake, source = capture
    fake.opened = False
    with pytest.raises(VideoDecodeError):
        OpenCVVideoDecoder(source)
    assert fake.releases == 1


def test_rotation_control_required_and_released(capture) -> None:
    fake, source = capture
    fake.rotation_control = False
    with pytest.raises(VideoDecodeError, match="rotation"):
        OpenCVVideoDecoder(source)
    assert fake.releases == 1


def test_rgb_immutable_and_false_read_ignores_stale_array(capture) -> None:
    fake, source = capture
    bgr = np.array([[[3, 2, 1]]], dtype=np.uint8)
    fake.frames.extend([(True, bgr), (False, bgr)])
    decoder = OpenCVVideoDecoder(source)
    try:
        frame = decoder.read()
        assert frame is not None
        bgr[:] = 99
        assert frame.rgb.tolist() == [[[1, 2, 3]]]
        with pytest.raises(ValueError):
            frame.rgb.setflags(write=True)
        assert decoder.read() is None
        assert decoder.metadata.reported_fps is None
        assert decoder.metadata.fourcc_hint is None
        assert decoder.metadata.reported_frame_count is None
    finally:
        decoder.close()
    assert fake.releases == 1


@pytest.mark.parametrize(
    "frame",
    [
        None,
        np.zeros((1, 1, 3), dtype=np.uint16),
        np.zeros((1, 1), dtype=np.uint8),
        np.zeros((0, 1, 3), dtype=np.uint8),
    ],
)
def test_invalid_native_frame_rejected(capture, frame) -> None:
    fake, source = capture
    fake.frames.append((True, frame))
    decoder = OpenCVVideoDecoder(source)
    try:
        with pytest.raises(VideoDecodeError, match="BGR8"):
            decoder.read()
    finally:
        decoder.close()


def test_in_stream_geometry_change_rejected(capture) -> None:
    fake, source = capture
    fake.frames.extend(
        [(True, np.zeros((1, 1, 3), np.uint8)), (True, np.zeros((2, 1, 3), np.uint8))]
    )
    decoder = OpenCVVideoDecoder(source)
    try:
        assert decoder.read() is not None
        with pytest.raises(VideoDecodeError, match="geometry"):
            decoder.read()
    finally:
        decoder.close()


def test_candidate_seek_checks_source_revision_before_native_call(capture) -> None:
    fake, source = capture
    decoder = OpenCVVideoDecoder(source)
    try:
        source.path.write_bytes(b"changed bytes")
        with pytest.raises(VideoSourceChangedError):
            decoder.seek_candidate(3)
        assert fake.set_calls == [(cv2.CAP_PROP_ORIENTATION_AUTO, 0)]
    finally:
        decoder.close()


def test_cancel_during_native_read_restarts_sequential_oracle(monkeypatch, tmp_path) -> None:
    path = tmp_path / "cancel.mp4"
    path.write_bytes(b"fake")
    source = VideoSourceRevision.capture(path)
    event = Event()
    captures: list[FakeCapture] = []

    class CancelCapture(FakeCapture):
        def read(self):
            result = super().read()
            event.set()
            return result

    def factory(*_):
        capture = CancelCapture() if not captures else FakeCapture()
        capture.frames.append((True, np.array([[[3, 2, 1]]], dtype=np.uint8)))
        captures.append(capture)
        return capture

    monkeypatch.setattr(cv2, "VideoCapture", factory)
    reader = SequentialIndexReader(lambda: OpenCVVideoDecoder(source))
    try:
        with cancellation_scope(event), pytest.raises(CooperativeCancellation):
            reader.read_at(0)
        assert captures[0].releases == 1
        event.clear()
        frame = reader.read_at(0)
        assert frame.index == 0
        assert frame.payload.rgb.tolist() == [[[1, 2, 3]]]
        assert len(captures) == 2
    finally:
        reader.close()
