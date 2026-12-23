"""Latest-request scheduling for indexed video; the executor never owns Qt."""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from threading import Condition, Event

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
                result = self.session.read(
                    request.index, request.offset, verify=request.verify, cancel=cancel
                )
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


class _PlaybackRun:
    """Single-slot prefetch mailbox; producer and GUI share only immutable pairs."""

    def __init__(self, request: VideoRequest) -> None:
        self.request = request
        self.cancel = Event()
        self.condition = Condition()
        self.due = request.index
        self.ready: VideoOutcome | None = None

    def stop(self) -> None:
        self.cancel.set()
        with self.condition:
            self.ready = None
            self.condition.notify_all()

    def consume(self, due: int) -> VideoOutcome | None:
        with self.condition:
            self.due = max(self.due, due)
            outcome = self.ready
            if outcome is not None and outcome.request.index <= due:
                self.ready = None
                self.condition.notify_all()
                return outcome
            return None

    def produce(self, worker: _VideoWorker) -> None:
        index = self.request.index
        while not self.cancel.is_set():
            with self.condition:
                # Advance towards the absolute playback clock, skipping paired
                # ordinals only. Sequential readers still validate discarded
                # native frames without allocating RGB for them.
                index = max(index, min(self.due, index + 4))
            request = VideoRequest(
                self.request.epoch,
                self.request.paths,
                index,
                self.request.offset,
                False,
            )
            outcome = worker.decode(request, self.cancel)
            with self.condition:
                if self.cancel.is_set():
                    return
                self.ready = outcome
                if outcome.presentation is None:
                    return
                # Backpressure: the next decode starts as soon as the GUI takes
                # this pair, independent of the regular exact-request round trip.
                self.condition.wait_for(lambda: self.ready is None or self.cancel.is_set())
            index += 1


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
        self._stream_future: Future[None] | None = None
        self._run: _PlaybackRun | None = None
        self._cancel: Event | None = None
        self._pending: VideoRequest | None = None
        self._latest: VideoRequest | None = None
        self._want_release = False
        self._closing = False
        self.closed = False
        self.release_error: str | None = None

    @property
    def busy(self) -> bool:
        return (
            self._future is not None
            or self._drain is not None
            or self._pending is not None
            or self._stream_future is not None
        )

    def request(self, request: VideoRequest) -> None:
        if self._closing:
            return
        self.stop_playback()
        self._latest = request
        self._pending = request
        if self._cancel is not None:
            self._cancel.set()
        self._advance()

    def start_playback(self, request: VideoRequest) -> bool:
        """Produce complete exact ordinal pairs until stopped or unavailable."""
        if self._closing or self.busy or self._run is not None:
            return False
        self._latest = None
        run = _PlaybackRun(request)
        self._run = run
        self._stream_future = self._executor.submit(run.produce, self._worker)
        return True

    def poll_playback(self, due_index: int) -> VideoOutcome | None:
        run = self._run
        if run is None or self._closing:
            return None
        return run.consume(due_index)

    def stop_playback(self) -> None:
        run, self._run = self._run, None
        if run is not None:
            run.stop()

    def release(self) -> None:
        self.stop_playback()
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
        if (
            self._future is not None
            or self._drain is not None
            or self._stream_future is not None
            or self.closed
        ):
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
        if self._stream_future is not None and self._stream_future.done():
            future_stream, self._stream_future = self._stream_future, None
            try:
                future_stream.result()
            except Exception as exc:
                run = self._run
                if run is not None:
                    with run.condition:
                        run.ready = VideoOutcome(run.request, None, type(exc).__name__)
        if self._drain is not None and self._drain.done():
            future_drain, self._drain = self._drain, None
            try:
                future_drain.result()
            except Exception as exc:
                self.release_error = type(exc).__name__
        self._advance()
        return result
