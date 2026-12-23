"""Worker-owned indexed playback data session; no Qt or catalog dependencies."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from threading import current_thread
from time import monotonic

from pixelscope.core.cancellation import cancellation_checkpoint
from pixelscope.core.video_pairing import plan_indexed_pair
from pixelscope.io.video_decoder import (
    DecodedVideoFrame,
    OpenCVVideoDecoder,
    VideoMetadata,
    VideoSourceRevision,
)
from pixelscope.io.video_index_reader import (
    FrameUnavailableError,
    IndexedFrame,
    SequentialIndexReader,
)

DEFAULT_VIDEO_CACHE_BYTES = 96 * 1024 * 1024


@dataclass(frozen=True)
class VideoPresentation:
    """One atomic, exact decoded ordinal (or pair) and its display hints."""

    frames: tuple[IndexedFrame[DecodedVideoFrame], ...]
    metadata: tuple[VideoMetadata, ...]
    offset: int

    @property
    def reference_index(self) -> int:
        return self.frames[0].index


class _Stream:
    def __init__(self, source: VideoSourceRevision) -> None:
        self.source = source
        self.metadata: VideoMetadata | None = None
        self.reader = SequentialIndexReader(self._open)

    def _open(self) -> OpenCVVideoDecoder:
        decoder = OpenCVVideoDecoder(self.source)
        self.metadata = decoder.metadata
        return decoder


class VideoPlaybackSession:
    """Single-thread session with byte-bounded retained decoded-frame LRU.

    Cache budget excludes current UI frame, in-flight pair and native decoder
    buffers. Source revision checks on seeks and periodically during playback
    are best effort, not hashing or an atomic file snapshot.
    """

    def __init__(
        self,
        paths: tuple[Path, ...],
        cache_bytes: int = DEFAULT_VIDEO_CACHE_BYTES,
        *,
        revisions: tuple[VideoSourceRevision, ...] | None = None,
    ) -> None:
        if not 1 <= len(paths) <= 2:
            raise ValueError("Select one or two videos")
        if cache_bytes < 0:
            raise ValueError("Cache budget must be nonnegative")
        self._owner = current_thread()
        if revisions is None:
            revisions = tuple(VideoSourceRevision.capture(path) for path in paths)
        if len(revisions) != len(paths):
            raise ValueError("Revision count must match source count")
        self._streams = tuple(_Stream(revision) for revision in revisions)
        self._cache: OrderedDict[tuple[int, int], IndexedFrame[DecodedVideoFrame]] = OrderedDict()
        self._bytes = 0
        self._budget = cache_bytes
        self._last_revision_check = 0.0
        self._closed = False

    def _require_owner(self) -> None:
        if self._owner is not current_thread():
            raise RuntimeError("Playback session requires its owning worker")

    @property
    def cache_bytes(self) -> int:
        return self._bytes

    def _verify(self, force: bool) -> None:
        if force or monotonic() - self._last_revision_check >= 1.0:
            try:
                for stream in self._streams:
                    stream.source.assert_unchanged()
            except Exception:
                self.close()
                raise
            self._last_revision_check = monotonic()

    def _frame(self, slot: int, ordinal: int) -> IndexedFrame[DecodedVideoFrame]:
        key = (slot, ordinal)
        frame = self._cache.get(key)
        if frame is not None:
            self._cache.move_to_end(key)
            return frame
        frame = self._streams[slot].reader.read_at(ordinal)
        size = frame.payload.rgb.nbytes
        if size <= self._budget:
            while self._cache and self._bytes + size > self._budget:
                _, removed = self._cache.popitem(last=False)
                self._bytes -= removed.payload.rgb.nbytes
            self._cache[key] = frame
            self._bytes += size
        return frame

    def read(self, index: int, offset: int = 0, *, verify: bool = True) -> VideoPresentation:
        self._require_owner()
        if self._closed:
            raise RuntimeError("Playback session is closed")
        cancellation_checkpoint()
        self._verify(verify)
        ordinals: tuple[int, ...]
        if len(self._streams) == 2:
            pair = plan_indexed_pair(index, target_offset=offset)
            if pair is None:
                raise FrameUnavailableError(index, index)
            ordinals = (pair.reference_index, pair.target_index)
        else:
            if index < 0 or offset:
                raise ValueError("Single video requires nonnegative index and zero offset")
            ordinals = (index,)
        frames = tuple(self._frame(slot, ordinal) for slot, ordinal in enumerate(ordinals))
        cancellation_checkpoint()
        self._verify(verify)
        metadata = tuple(stream.metadata for stream in self._streams)
        if any(item is None for item in metadata):
            raise RuntimeError("Decoded stream has no metadata")
        return VideoPresentation(
            frames, tuple(item for item in metadata if item is not None), offset
        )

    def close(self) -> None:
        self._require_owner()
        if self._closed:
            return
        self._closed = True
        self._cache.clear()
        self._bytes = 0
        try:
            self._streams[0].reader.close()
        finally:
            if len(self._streams) == 2:
                self._streams[1].reader.close()
