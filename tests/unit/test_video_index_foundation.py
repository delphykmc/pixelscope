from __future__ import annotations

import unittest
from threading import Event, Thread

from pixelscope.core.cancellation import CooperativeCancellation, cancellation_scope
from pixelscope.core.video_pairing import IndexedVideoPair, plan_indexed_pair
from pixelscope.io.video_index_reader import FrameUnavailableError, SequentialIndexReader


class FakeDecoder:
    def __init__(self, frames: tuple[int, ...]) -> None:
        self.frames = iter(frames)
        self.reads = 0
        self.closes = 0

    def read(self) -> int | None:
        self.reads += 1
        return next(self.frames, None)

    def close(self) -> None:
        self.closes += 1


class VideoIndexFoundationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.opened: list[FakeDecoder] = []

        def factory() -> FakeDecoder:
            decoder = FakeDecoder((10, 20, 30, 40, 50))
            self.opened.append(decoder)
            return decoder

        self.reader = SequentialIndexReader(factory)
        self.addCleanup(self.reader.close)

    def test_forward_oracle_counts_decoded_frames_not_header(self) -> None:
        frame = self.reader.read_at(2)
        self.assertEqual((frame.index, frame.payload), (2, 30))
        self.assertEqual(self.reader.read_at(4).payload, 50)
        self.assertEqual(len(self.opened), 1)
        self.assertEqual(self.opened[0].reads, 5)

    def test_backward_and_repeat_reopen_from_start(self) -> None:
        self.reader.read_at(4)
        self.assertEqual(self.reader.read_at(1).payload, 20)
        self.assertEqual(self.reader.read_at(1).payload, 20)
        self.assertEqual([d.reads for d in self.opened], [5, 2, 2])
        self.assertEqual([d.closes for d in self.opened], [1, 1, 0])

    def test_unavailable_never_repeats_last_frame(self) -> None:
        self.reader.read_at(4)
        with self.assertRaises(FrameUnavailableError) as caught:
            self.reader.read_at(7)
        self.assertEqual(caught.exception.stopped_index, 5)
        self.assertEqual(caught.exception.requested_index, 7)
        self.assertEqual(self.opened[0].closes, 1)
        self.assertEqual(self.reader.read_at(0).payload, 10)

    def test_cancel_before_open_does_not_open_decoder(self) -> None:
        event = Event()
        event.set()
        with cancellation_scope(event), self.assertRaises(CooperativeCancellation):
            self.reader.read_at(1)
        self.assertEqual(self.opened, [])

    def test_cancel_after_native_read_revokes_publication(self) -> None:
        event = Event()

        class CancelOnRead(FakeDecoder):
            def read(self) -> int | None:
                frame = super().read()
                event.set()
                return frame

        decoder = CancelOnRead((10, 20))
        reader = SequentialIndexReader(lambda: decoder)
        self.addCleanup(reader.close)
        with cancellation_scope(event), self.assertRaises(CooperativeCancellation):
            reader.read_at(0)
        self.assertEqual(decoder.reads, 1)
        event.clear()
        # The read consumed ordinal 0 even though it did not publish.
        self.assertEqual(reader.read_at(1).payload, 20)

    def test_read_error_releases_decoder_on_owner(self) -> None:
        class BrokenDecoder(FakeDecoder):
            def read(self) -> int | None:
                raise OSError("synthetic decode failure")

        decoder = BrokenDecoder(())
        reader = SequentialIndexReader(lambda: decoder)
        self.addCleanup(reader.close)
        with self.assertRaises(OSError):
            reader.read_at(0)
        self.assertEqual(decoder.closes, 1)

    def test_negative_read_is_rejected_before_open(self) -> None:
        with self.assertRaises(ValueError):
            self.reader.read_at(-1)
        self.assertEqual(self.opened, [])

    def test_close_is_idempotent_and_terminal(self) -> None:
        self.reader.read_at(0)
        self.reader.close()
        self.reader.close()
        self.assertEqual(self.opened[0].closes, 1)
        with self.assertRaises(RuntimeError):
            self.reader.read_at(0)

    def test_foreign_thread_cannot_read_or_release(self) -> None:
        self.reader.read_at(0)
        failures: list[str] = []

        def wrong_worker() -> None:
            for operation in (lambda: self.reader.read_at(1), self.reader.close):
                try:
                    operation()
                except RuntimeError as exc:
                    failures.append(str(exc))

        thread = Thread(target=wrong_worker)
        thread.start()
        thread.join()
        self.assertEqual(len(failures), 2)
        self.assertEqual(self.opened[0].reads, 1)
        self.assertEqual(self.opened[0].closes, 0)

    def test_offset_sign_and_known_overlap(self) -> None:
        self.assertIsNone(plan_indexed_pair(0, target_offset=-2))
        self.assertEqual(plan_indexed_pair(4, target_offset=-2), IndexedVideoPair(4, 2))
        self.assertEqual(plan_indexed_pair(0, target_offset=2), IndexedVideoPair(0, 2))
        self.assertIsNone(plan_indexed_pair(4, target_offset=2, verified_target_count=6))
        self.assertIsNone(plan_indexed_pair(4, target_offset=-2, verified_reference_count=4))

    def test_unknown_count_is_candidate_not_proven_eof(self) -> None:
        self.assertEqual(
            plan_indexed_pair(10_000, target_offset=0), IndexedVideoPair(10_000, 10_000)
        )
        self.assertIsNone(plan_indexed_pair(0, target_offset=0, verified_target_count=0))
        with self.assertRaises(ValueError):
            plan_indexed_pair(-1, target_offset=0)
        with self.assertRaises(ValueError):
            plan_indexed_pair(0, target_offset=0, verified_target_count=-1)
