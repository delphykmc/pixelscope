"""Worker-owned OpenCV decoder for the V01 decoded-RGB8 capability gate."""

from __future__ import annotations

import math
import stat
from dataclasses import dataclass, field
from pathlib import Path
from threading import current_thread
from typing import cast

import cv2
import numpy as np
from numpy.typing import NDArray

from pixelscope.core.cancellation import cancellation_checkpoint

MAX_RGB_BYTES = 64 * 1024 * 1024


class VideoDecodeError(RuntimeError):
    """Video could not be opened or decoded in the supported domain."""


class VideoSourceChangedError(VideoDecodeError):
    """Source revision no longer matches the captured metadata."""


@dataclass(frozen=True)
class VideoSourceRevision:
    """Best-effort file revision, not content attestation."""

    path: Path = field(repr=False)
    size: int
    mtime_ns: int
    ctime_ns: int
    device: int
    inode: int

    @classmethod
    def capture(cls, path: Path) -> VideoSourceRevision:
        try:
            resolved = path.resolve(strict=True)
            info = resolved.stat()
        except OSError as exc:
            raise VideoDecodeError("Video file is unavailable") from exc
        if not stat.S_ISREG(info.st_mode) or resolved.suffix.lower() not in (".mp4", ".avi"):
            raise VideoDecodeError("Expected a regular MP4 or AVI file")
        return cls(
            resolved, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_dev, info.st_ino
        )

    def assert_unchanged(self) -> None:
        try:
            current = self.capture(self.path)
        except VideoDecodeError as exc:
            raise VideoSourceChangedError("Video source is unavailable") from exc
        if current != self:
            raise VideoSourceChangedError("Video source revision changed")


@dataclass(frozen=True)
class VideoMetadata:
    """Container/backend properties are hints, never an exact timeline."""

    backend: str
    container_hint: str
    fourcc_hint: str | None
    reported_fps: float | None
    reported_frame_count: int | None
    reported_width: int | None
    reported_height: int | None
    decoded_domain: str = "RGB8 (decoder conversion; native color metadata unknown)"
    timestamp_mode: str = "unverified"


@dataclass(frozen=True, eq=False)
class DecodedVideoFrame:
    """Immutable RGB8 output with source revision; no claimed index or PTS."""

    source: VideoSourceRevision
    rgb: NDArray[np.uint8] = field(repr=False, compare=False)

    @property
    def shape(self) -> tuple[int, ...]:
        return self.rgb.shape


def _positive_float(value: float) -> float | None:
    return value if math.isfinite(value) and value > 0 else None


def _positive_int(value: float) -> int | None:
    return int(value) if math.isfinite(value) and value > 0 and value.is_integer() else None


def _fourcc(value: float) -> str | None:
    number = _positive_int(value)
    if number is None or number > 0xFFFFFFFF:
        return None
    chars = "".join(chr((number >> (8 * i)) & 0xFF) for i in range(4))
    return chars if chars.isascii() and chars.isprintable() else None


class OpenCVVideoDecoder:
    """One FFmpeg capture on its creating thread, never a UI/pool-shared handle.

    read() is sequential from the beginning unless seek_candidate() has been
    called; the latter is a diagnostic-only, unverified positioning operation.
    Use a separate instance for the sequential oracle. A false native read
    means no frame, not a verified EOF. No PTS is synthesized from FPS.

    The controller must check revision at operation/publication boundaries and
    fence cancellation, not stat each playback frame. Native read/release can
    block. The RGB allocation limit is checked *after* native decode; it is
    not a limit on codec-native allocations. A cancellation raised by read()
    can consume a native frame without delivering it; a positional caller must
    reopen/reset (SequentialIndexReader does so on exception).
    """

    def __init__(
        self,
        source: VideoSourceRevision,
        *,
        max_rgb_bytes: int = MAX_RGB_BYTES,
    ) -> None:
        if max_rgb_bytes <= 0:
            raise ValueError("Frame byte limit must be positive")
        self._owner = current_thread()
        self._source = source
        self._max_rgb_bytes = max_rgb_bytes
        self._shape: tuple[int, ...] | None = None
        self._capture: cv2.VideoCapture | None = None
        cancellation_checkpoint()
        source.assert_unchanged()
        capture = cv2.VideoCapture(str(source.path), cv2.CAP_FFMPEG)
        try:
            if not capture.isOpened() or capture.getBackendName() != "FFMPEG":
                raise VideoDecodeError("FFmpeg video capture unavailable or unsupported")
            # Avoid a silent presentation rotation; no native orientation claim.
            if (
                not capture.set(cv2.CAP_PROP_ORIENTATION_AUTO, 0)
                or capture.get(cv2.CAP_PROP_ORIENTATION_AUTO) != 0
            ):
                raise VideoDecodeError("Cannot disable automatic video rotation")
            self.metadata = VideoMetadata(
                backend="FFMPEG",
                container_hint=source.path.suffix.lower(),
                fourcc_hint=_fourcc(capture.get(cv2.CAP_PROP_FOURCC)),
                reported_fps=_positive_float(capture.get(cv2.CAP_PROP_FPS)),
                reported_frame_count=_positive_int(capture.get(cv2.CAP_PROP_FRAME_COUNT)),
                reported_width=_positive_int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)),
                reported_height=_positive_int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT)),
            )
            source.assert_unchanged()
            cancellation_checkpoint()
        except BaseException:
            capture.release()
            raise
        self._capture = capture

    def _require_owner(self) -> None:
        if current_thread() is not self._owner:
            raise RuntimeError("Video capture must be accessed by its owning worker")

    def _require_capture(self) -> cv2.VideoCapture:
        self._require_owner()
        if self._capture is None:
            raise VideoDecodeError("Video capture is closed")
        return self._capture

    def assert_unchanged(self) -> None:
        self._require_owner()
        self._source.assert_unchanged()

    def _read_bgr(self) -> NDArray[np.uint8] | None:
        capture = self._require_capture()
        cancellation_checkpoint()
        ok, bgr = capture.read()
        cancellation_checkpoint()
        if not ok:
            return None
        if (
            bgr is None
            or bgr.dtype != np.uint8
            or bgr.ndim != 3
            or bgr.shape[2] != 3
            or bgr.size == 0
        ):
            raise VideoDecodeError("Expected a nonempty decoded BGR8 frame")
        if bgr.nbytes > self._max_rgb_bytes:
            raise VideoDecodeError("Decoded frame exceeds RGB byte limit")
        if self._shape is not None and bgr.shape != self._shape:
            raise VideoDecodeError("Decoded video geometry changed")
        self._shape = bgr.shape
        return cast(NDArray[np.uint8], bgr)

    def discard(self) -> bool:
        """Consume one sequential decoded frame; validate format without RGB allocation."""
        return self._read_bgr() is not None

    def read(self) -> DecodedVideoFrame | None:
        bgr = self._read_bgr()
        if bgr is None:
            return None
        # bytes ownership also prevents re-enabling numpy's write flag.
        rgb_bytes = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB).tobytes()
        rgb = np.frombuffer(rgb_bytes, dtype=np.uint8).reshape(bgr.shape)
        cancellation_checkpoint()
        return DecodedVideoFrame(self._source, rgb)

    def seek_candidate(self, index: int) -> DecodedVideoFrame | None:
        """Request native index seek, but never claim exact ordinal identity."""
        if index < 0:
            raise ValueError("Frame index must be non-negative")
        capture = self._require_capture()
        cancellation_checkpoint()
        self.assert_unchanged()
        if not capture.set(cv2.CAP_PROP_POS_FRAMES, float(index)):
            return None
        result = self.read()
        self.assert_unchanged()
        return result

    def close(self) -> None:
        self._require_owner()
        capture = self._capture
        self._capture = None
        if capture is not None:
            capture.release()
