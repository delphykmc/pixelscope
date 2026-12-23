"""Worker-owned indexed playback; one decoder owner per stream, no Qt."""

from __future__ import annotations

from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from threading import Event, current_thread
from time import monotonic

from pixelscope.core.cancellation import cancellation_checkpoint, cancellation_scope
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
    """Owner-affine reader and per-stream share of the total retained cache."""

    def __init__(self, source: VideoSourceRevision, budget: int) -> None:
        self.source = source
        self.metadata: VideoMetadata | None = None
        self.reader = SequentialIndexReader(self._open)
        self._budget = budget
        self.cache: OrderedDict[int, IndexedFrame[DecodedVideoFrame]] = OrderedDict()
        self.cache_bytes = 0

    def _open(self) -> OpenCVVideoDecoder:
        decoder = OpenCVVideoDecoder(self.source)
        self.metadata = decoder.metadata
        return decoder

    def read(self, ordinal: int, cancel: Event | None = None) -> IndexedFrame[DecodedVideoFrame]:
        if cancel is not None:
            with cancellation_scope(cancel):
                return self._read(ordinal)
        return self._read(ordinal)

    def _read(self, ordinal: int) -> IndexedFrame[DecodedVideoFrame]:
        cancellation_checkpoint()
        frame = self.cache.get(ordinal)
        if frame is not None:
            self.cache.move_to_end(ordinal)
            return frame
        frame = self.reader.read_at(ordinal)
        size = frame.payload.rgb.nbytes
        if size <= self._budget:
            while self.cache and self.cache_bytes + size > self._budget:
                _, removed = self.cache.popitem(last=False)
                self.cache_bytes -= removed.payload.rgb.nbytes
            self.cache[ordinal] = frame
            self.cache_bytes += size
        return frame

    def close(self) -> None:
        self.cache.clear()
        self.cache_bytes = 0
        self.reader.close()


class VideoPlaybackSession:
    """A owns the calling worker; B owns a dedicated single worker.

    No pair publishes until both owners finish. The 96 MiB LRU budget is split
    across streams; current UI/mailbox/in-flight RGB and native buffers are
    separate. The coordinator may wait on B, never the GUI thread.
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
        self._a = _Stream(revisions[0], cache_bytes // len(paths))
        self._b: _Stream | None = None
        self._b_pool: ThreadPoolExecutor | None = None
        if len(paths) == 2:
            pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="video-target")
            try:
                self._b = pool.submit(
                    _Stream, revisions[1], cache_bytes - cache_bytes // 2
                ).result()
            except BaseException:
                pool.shutdown(wait=True)
                raise
            self._b_pool = pool
        self._revisions = revisions
        self._last_revision_check = 0.0
        self._closed = False

    def _require_owner(self) -> None:
        if self._owner is not current_thread():
            raise RuntimeError("Playback session requires its owning worker")

    @property
    def cache_bytes(self) -> int:
        self._require_owner()
        return self._a.cache_bytes + (self._b.cache_bytes if self._b is not None else 0)

    def _verify(self, force: bool) -> None:
        if force or monotonic() - self._last_revision_check >= 1.0:
            try:
                for revision in self._revisions:
                    revision.assert_unchanged()
            except Exception:
                self.close()
                raise
            self._last_revision_check = monotonic()

    def read(
        self, index: int, offset: int = 0, *, verify: bool = True, cancel: Event | None = None
    ) -> VideoPresentation:
        self._require_owner()
        if self._closed:
            raise RuntimeError("Playback session is closed")
        cancellation_checkpoint()
        self._verify(verify)
        future: Future[IndexedFrame[DecodedVideoFrame]] | None = None
        if self._b is not None:
            pair = plan_indexed_pair(index, target_offset=offset)
            if pair is None:
                raise FrameUnavailableError(index, index)
            assert self._b_pool is not None
            future = self._b_pool.submit(self._b.read, pair.target_index, cancel)
        elif index < 0 or offset:
            raise ValueError("Single video requires nonnegative index and zero offset")

        try:
            a = self._a.read(index, cancel)
        except BaseException:
            # Never close/reuse a decoder while a native read is still active.
            if future is not None:
                with suppress(Exception):
                    future.result()
            raise
        frames = (a,) if future is None else (a, future.result())
        cancellation_checkpoint()
        self._verify(verify)
        metadata = (self._a.metadata,) if self._b is None else (self._a.metadata, self._b.metadata)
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
        try:
            self._a.close()
        finally:
            if self._b_pool is not None and self._b is not None:
                try:
                    self._b_pool.submit(self._b.close).result()
                finally:
                    self._b_pool.shutdown(wait=True)
