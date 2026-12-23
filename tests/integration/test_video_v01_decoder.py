from __future__ import annotations

import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import pytest
from scripts.video_v01_fixtures import (
    ENCODERS,
    FIXTURE_DIR,
    FRAME_COUNT,
    HEIGHT,
    WIDTH,
    verify_truth,
)
from scripts.video_v01_probe import probe

from pixelscope.core.cancellation import CooperativeCancellation, cancellation_scope
from pixelscope.io.video_decoder import (
    OpenCVVideoDecoder,
    VideoDecodeError,
    VideoSourceChangedError,
    VideoSourceRevision,
)
from pixelscope.io.video_index_reader import FrameUnavailableError, SequentialIndexReader


@pytest.mark.parametrize("filename", [filename for filename, _ in ENCODERS.values()])
def test_codec_fixture_truth_and_candidate_seek(filename: str, tmp_path: Path) -> None:
    path = tmp_path / ("영상-" + filename)
    shutil.copyfile(FIXTURE_DIR / filename, path)
    report = probe(path, FRAME_COUNT, WIDTH, HEIGHT)
    assert report["pass"], report
    assert report["truth_matches"] == FRAME_COUNT
    assert report["seek_matches"] == report["seek_attempts"] == FRAME_COUNT + 3
    assert report["timestamp_mode"] == "unverified"


def test_real_oracle_backward_eof_and_immutable_payload() -> None:
    source = VideoSourceRevision.capture(FIXTURE_DIR / "h264_long_gop.mp4")
    reader = SequentialIndexReader(lambda: OpenCVVideoDecoder(source))
    try:
        first = reader.read_at(0).payload
        last = reader.read_at(FRAME_COUNT - 1).payload
        assert verify_truth(first.rgb, 0, WIDTH, HEIGHT)
        assert verify_truth(last.rgb, FRAME_COUNT - 1, WIDTH, HEIGHT)
        assert first.source == last.source == source
        assert first.rgb.flags.c_contiguous and not first.rgb.flags.writeable
        with pytest.raises(ValueError):
            first.rgb.setflags(write=True)
        with pytest.raises(FrameUnavailableError):
            reader.read_at(FRAME_COUNT)
        again = reader.read_at(3).payload
        assert verify_truth(again.rgb, 3, WIDTH, HEIGHT)
        assert verify_truth(first.rgb, 0, WIDTH, HEIGHT)
    finally:
        reader.close()


def test_revision_changed_refuses_reopen(tmp_path: Path) -> None:
    path = tmp_path / "change.avi"
    shutil.copyfile(FIXTURE_DIR / "mjpeg.avi", path)
    source = VideoSourceRevision.capture(path)
    decoder = OpenCVVideoDecoder(source)
    try:
        # Windows may restrict writing to an open file. Test source mutation
        # after explicit release, and independently test worker ownership below.
        assert decoder.read() is not None
    finally:
        decoder.close()
    with path.open("ab") as stream:
        stream.write(b"changed")
    with pytest.raises(VideoSourceChangedError):
        source.assert_unchanged()
    with pytest.raises(VideoSourceChangedError):
        OpenCVVideoDecoder(source)


@pytest.mark.parametrize("filename", ["corrupt.mp4", "corrupt.avi"])
def test_invalid_or_truncated_open(filename: str, tmp_path: Path) -> None:
    path = tmp_path / filename
    path.write_bytes((FIXTURE_DIR / "h264_long_gop.mp4").read_bytes()[:32])
    with pytest.raises(VideoDecodeError):
        OpenCVVideoDecoder(VideoSourceRevision.capture(path))


def test_regular_supported_container_required(tmp_path: Path) -> None:
    path = tmp_path / "unsupported.mov"
    path.write_bytes(b"not video")
    with pytest.raises(VideoDecodeError):
        VideoSourceRevision.capture(path)
    with pytest.raises(VideoDecodeError):
        VideoSourceRevision.capture(tmp_path / "absent.mp4")
    folder = tmp_path / "folder.avi"
    folder.mkdir()
    with pytest.raises(VideoDecodeError):
        VideoSourceRevision.capture(folder)


def test_capture_owner_close_and_cancellation() -> None:
    source = VideoSourceRevision.capture(FIXTURE_DIR / "mjpeg.avi")
    decoder = OpenCVVideoDecoder(source)
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            for action in (decoder.read, decoder.close, decoder.assert_unchanged):
                with pytest.raises(RuntimeError, match="owning worker"):
                    executor.submit(action).result()
        cancel = Event()
        cancel.set()
        with cancellation_scope(cancel), pytest.raises(CooperativeCancellation):
            decoder.read()
        frame = decoder.read()
        assert frame is not None and verify_truth(frame.rgb, 0, WIDTH, HEIGHT)
    finally:
        decoder.close()
        decoder.close()
    with pytest.raises(VideoDecodeError, match="closed"):
        decoder.read()


def test_frame_output_limit() -> None:
    decoder = OpenCVVideoDecoder(
        VideoSourceRevision.capture(FIXTURE_DIR / "mjpeg.avi"), max_rgb_bytes=WIDTH * HEIGHT
    )
    try:
        with pytest.raises(VideoDecodeError, match="byte limit"):
            decoder.read()
    finally:
        decoder.close()


def test_truncated_avi_never_returns_last_frame_as_next(tmp_path: Path) -> None:
    encoded = (FIXTURE_DIR / "mjpeg.avi").read_bytes()
    path = tmp_path / "truncated.avi"
    path.write_bytes(encoded[: len(encoded) // 2])
    source = VideoSourceRevision.capture(path)
    try:
        decoder = OpenCVVideoDecoder(source)
    except VideoDecodeError:
        # Backends may refuse truncated containers before decode.
        return
    try:
        delivered = 0
        for index in range(FRAME_COUNT):
            frame = decoder.read()
            if frame is None:
                break
            assert verify_truth(frame.rgb, index, WIDTH, HEIGHT)
            delivered += 1
        assert delivered < FRAME_COUNT
    finally:
        decoder.close()
