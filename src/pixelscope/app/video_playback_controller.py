"""Latest-request scheduling for indexed video; the executor never owns Qt."""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from threading import Event

from pixelscope.core.cancellation import CooperativeCancellation, cancellation_scope
from pixelscope.io.video_decoder import VideoSourceChangedError, VideoSourceRevision
from pixelscope.io.video_playback_session import VideoPlaybackSession, VideoPresentation


@dataclass(frozen=True)
class VideoRequest:
    epoch: int
    paths: tuple[Path, ...]
    index: int
    offset: int = 0
    verify: bool = True


@dataclass(frozen=True)
class VideoOutcome:
    request: VideoRequest
    presentation: VideoPresentation | None
    error: str | None = None


class _VideoWorker:
    """Only called on the executor's single thread."""

    def __init__(self) -> None:
        self.session: VideoPlaybackSession | None = None
        self.key: tuple[int, tuple[Path, ...]] | None = None
        self.revisions: tuple[VideoSourceRevision, ...] | None = None
        self.invalidated = False

    def decode(self, request: VideoRequest, cancel: Event) -> VideoOutcome:
        try:
            with cancellation_scope(cancel):
                key = (request.epoch, request.paths)
                if self.key != key:
                    self.close()
                    self.key = key
                if self.invalidated:
                    raise VideoSourceChangedError("Reselect changed video source")
                if self.revisions is None:
                    self.revisions = tuple(
                        VideoSourceRevision.capture(path) for path in request.paths
                    )
                if self.session is None:
                    self.session = VideoPlaybackSession(request.paths, revisions=self.revisions)
                assert self.session is not None
                result = self.session.read(request.index, request.offset, verify=request.verify)
                return VideoOutcome(request, result)
        except CooperativeCancellation:
            return VideoOutcome(request, None, "Cancelled")
        except Exception as exc:
            # No source path or native exception text is published.
            if isinstance(exc, VideoSourceChangedError):
                self.invalidated = True
            with suppress(Exception):
                self._close_session()
            return VideoOutcome(request, None, type(exc).__name__)

    def close(self) -> None:
        self.key = None
        self.revisions = None
        self.invalidated = False
        self._close_session()

    def _close_session(self) -> None:
        session, self.session = self.session, None
        if session is not None:
            session.close()


class VideoPlaybackController:
    """Caller polls from its owner thread; at most one running + one latest request.

    Closing revokes publication immediately and enqueues worker-affine release
    only after the native operation physically returns. The UI must keep
    polling until closed, not wait on a Future or join the executor.
    """

    def __init__(self) -> None:
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="video-decode")
        self._worker = _VideoWorker()
        self._future: Future[VideoOutcome] | None = None
        self._drain: Future[None] | None = None
        self._cancel: Event | None = None
        self._pending: VideoRequest | None = None
        self._latest: VideoRequest | None = None
        self._want_release = False
        self._closing = False
        self.closed = False
        self.release_error: str | None = None

    @property
    def busy(self) -> bool:
        return self._future is not None or self._drain is not None or self._pending is not None

    def request(self, request: VideoRequest) -> None:
        if self._closing:
            return
        self._latest = request
        self._pending = request
        if self._cancel is not None:
            self._cancel.set()
        self._advance()

    def release(self) -> None:
        self._latest = None
        self._pending = None
        self._want_release = True
        if self._cancel is not None:
            self._cancel.set()
        self._advance()

    def close(self) -> None:
        if not self._closing:
            self._closing = True
            self.release()

    def _advance(self) -> None:
        if self._future is not None or self._drain is not None or self.closed:
            return
        if self._want_release:
            self._want_release = False
            self._drain = self._executor.submit(self._worker.close)
        elif self._pending is not None and not self._closing:
            request, self._pending = self._pending, None
            self._cancel = Event()
            self._future = self._executor.submit(self._worker.decode, request, self._cancel)
        elif self._closing:
            self._executor.shutdown(wait=False)
            self.closed = True

    def poll(self) -> VideoOutcome | None:
        result = None
        if self._future is not None and self._future.done():
            future, self._future = self._future, None
            self._cancel = None
            outcome = future.result()
            # Identity, not value equality: repeated identical seeks still
            # invalidate an earlier request's publication authority.
            if outcome.request is self._latest and not self._closing:
                result = outcome
        if self._drain is not None and self._drain.done():
            future_drain, self._drain = self._drain, None
            try:
                future_drain.result()
            except Exception as exc:
                self.release_error = type(exc).__name__
        self._advance()
        return result
