"""Provisional sequential index oracle for Issue #265 (not wired into the UI)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from threading import current_thread
from typing import Generic, Protocol, TypeVar

from pixelscope.core.cancellation import cancellation_checkpoint

T = TypeVar("T")
T_co = TypeVar("T_co", covariant=True)


class SequentialDecoder(Protocol[T_co]):
    """One worker-owned decoder, opened at the start of a single video stream.

    A payload is a presentation-order frame; None means no frame was delivered.
    The adapter must not reuse/mutate payload storage after returning it.
    None alone is not evidence of a clean EOF or an authoritative frame count.
    """

    def read(self) -> T_co | None:
        ...

    def close(self) -> None:
        ...


class FrameUnavailableError(RuntimeError):
    """The sequential decoder did not deliver the requested frame."""

    def __init__(self, requested_index: int, stopped_index: int) -> None:
        super().__init__(
            f"Frame {requested_index} unavailable: decoding stopped at index {stopped_index}"
        )
        self.requested_index = requested_index
        self.stopped_index = stopped_index


@dataclass(frozen=True)
class IndexedFrame(Generic[T]):
    """A zero-based ordinal in the decoder's presentation sequence, not a PTS."""

    index: int
    payload: T


class SequentialIndexReader(Generic[T]):
    """Reference implementation for verifying candidate random seeks.

    Forward steps decode and discard intervening frames. A backward/repeated
    request reopens the stream and decodes from its beginning. The reader owns
    no frame cache and consults no nominal frame count, FPS or seek properties.

    Construct, read and close on one worker. Source revision verification,
    request/epoch publication fencing and physical drain belong to its future
    controller. Cooperative cancellation cannot interrupt a blocked native read.
    """

    def __init__(self, factory: Callable[[], SequentialDecoder[T]]) -> None:
        self._factory = factory
        self._owner = current_thread()
        self._decoder: SequentialDecoder[T] | None = None
        self._next_index = 0
        self._closed = False

    def _require_owner(self) -> None:
        if current_thread() is not self._owner:
            raise RuntimeError("Video decoder must be accessed by its owning worker")

    def _release(self) -> None:
        decoder = self._decoder
        self._decoder = None
        self._next_index = 0
        if decoder is not None:
            decoder.close()

    def read_at(self, index: int) -> IndexedFrame[T]:
        self._require_owner()
        if self._closed:
            raise RuntimeError("Video index reader is closed")
        if index < 0:
            raise ValueError("Frame index must be non-negative")
        cancellation_checkpoint()
        if index < self._next_index:
            self._release()
        if self._decoder is None:
            self._decoder = self._factory()
        while True:
            cancellation_checkpoint()
            ordinal = self._next_index
            try:
                # An optional discard operation consumes and validates the same
                # sequential decoder position without materializing RGB pixels.
                discard = getattr(self._decoder, "discard", None)
                if ordinal < index and callable(discard):
                    if not discard():
                        self._release()
                        raise FrameUnavailableError(index, ordinal)
                    self._next_index += 1
                    cancellation_checkpoint()
                    continue
                payload = self._decoder.read()
            except Exception:
                self._release()
                raise
            if payload is None:
                self._release()
                raise FrameUnavailableError(index, ordinal)
            self._next_index += 1
            cancellation_checkpoint()
            if ordinal == index:
                return IndexedFrame(index=ordinal, payload=payload)

    def close(self) -> None:
        self._require_owner()
        self._closed = True
        self._release()
