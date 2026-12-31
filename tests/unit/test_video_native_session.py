import ctypes as c
import threading
import unittest
from collections import deque
from pathlib import Path
from unittest.mock import Mock

from pixelscope.video import Command, Mode, Outcome, State, VideoError
from pixelscope.video import _abi as a
from pixelscope.video.runtime import Runtime
from pixelscope.video.session import Session


class Fake:
    def __init__(self):
        self.status = a.abi(a.Status)
        self.done = deque()
        self.next_id = 1
        self.requests = {}
        self.busy = False
        self.destroy_count = 0
        self.expected_queries = 0
        self.container_queries = 0
        self.container_count = 31

    def pv_create(self, output):
        output._obj.value = 42
        return 0

    def _submit(self, command, output):
        if self.busy:
            return a.Result.BUSY
        rid = self.next_id
        self.next_id += 1
        output._obj.value = rid
        self.requests[rid] = command
        self.status.outstanding_commands += 1
        return 0

    def pv_submit_open_progressive(self, handle, options, output):
        self.opts = options._obj
        self.status.state = State.OPENING
        if self.busy:
            self.status.state = State.CLOSED
        return self._submit(Command.OPEN, output)

    def pv_submit_open_aligned(self, handle, options, offsets, count, output):
        self.offsets = tuple(offsets[:count])
        return self.pv_submit_open_progressive(handle, options, output)

    def pv_get_alignment_seed(self, handle, stream, ordinal, pts):
        ordinal._obj.value = self.offsets[stream] - min(self.offsets)
        pts._obj.value = stream + ordinal._obj.value / 30
        return 0

    def pv_submit(self, handle, command, ordinal, output):
        return self._submit(command, output)

    def complete(self, rid, outcome=Outcome.OK, error=b""):
        raw = a.abi(a.Completion)
        raw.command, raw.request_id = self.requests.pop(rid), rid
        raw.outcome, raw.error = outcome, error
        self.done.append(raw)
        if raw.command == Command.OPEN:
            self.status.state = State.READY if outcome == Outcome.OK else State.CLOSED
            self.status.indexed_sets = 1
        elif raw.command == Command.CLOSE:
            self.status.state = State.CLOSED

    def pv_poll_completion(self, handle, output):
        if not self.done:
            return a.Result.EMPTY
        c.memmove(output, c.byref(self.done.popleft()), c.sizeof(a.Completion))
        self.status.outstanding_commands -= 1
        return 0

    def pv_get_status(self, handle, output):
        c.memmove(output, c.byref(self.status), c.sizeof(a.Status))
        return 0

    def pv_get_expected_sets(self, handle, output):
        self.expected_queries += 1
        output._obj.value = 30
        return 0

    def pv_get_container_sets(self, handle, output):
        self.container_queries += 1
        output._obj.value = self.container_count
        return 0

    def pv_request_shutdown(self, handle):
        for rid in list(self.requests):
            self.complete(rid, Outcome.CANCELLED)
        self.status.state = State.STOPPED
        return 0

    def pv_destroy(self, handle):
        self.destroy_count += 1
        return 0


class PreviewFake(Fake):
    def __init__(self):
        super().__init__()
        self.preview_marker = 0
        self.preview_ordinal = 0
        self.preview_opens = 0

    def pv_submit_open_fast_preview(self, handle, options, output):
        self.preview_opens += 1
        return self.pv_submit_open_progressive(handle, options, output)

    def pv_get_status_with_preview(self, handle, output, marker, ordinal):
        marker._obj.value = self.preview_marker
        ordinal._obj.value = self.preview_ordinal
        return self.pv_get_status(handle, output)


class PhoneComparisonTests(unittest.TestCase):
    def test_optional_export_and_common_count(self):
        paths = (r"C:\a.mp4", r"C:\b.mp4")
        lib = Fake()
        session = Session(lib)
        with self.assertRaisesRegex(VideoError, "PHONE_COMPARISON_RUNTIME_UNAVAILABLE"):
            session.open(paths, seconds=0, phone_compare=True)
        lib.pv_submit_open_phone_compare = lib.pv_submit_open_progressive
        req = session.open(paths, seconds=0, phone_compare=True)
        self.assertIsNotNone(req)
        lib.complete(req.id)
        session.poll()
        self.assertEqual(session.snapshot().expected_sets, 30)
        self.assertEqual(lib.container_queries, 0)
        lib.status.indexed_sets = 31
        with self.assertRaisesRegex(VideoError, "ABI_PHONE_COUNT"):
            session.snapshot()


class LocalProofFake(Fake):
    def __init__(self):
        super().__init__()
        self.marker = 0
        self.local_sets = 0

    def pv_submit_open_local_proof(self, handle, options, output):
        return self.pv_submit_open_progressive(handle, options, output)

    def pv_get_status_with_local_proof(self, handle, output, marker, count):
        marker._obj.value = self.marker
        count._obj.value = self.local_sets
        return self.pv_get_status(handle, output)


class LocalProofTests(unittest.TestCase):
    def test_missing_exports_fail_before_open(self):
        lib = Fake()
        with self.assertRaisesRegex(VideoError, "LOCAL_PROOF_RUNTIME_UNAVAILABLE"):
            Session(lib).open([r"C:\a.mp4"], seconds=0, local_proof=True)
        self.assertFalse(lib.requests)

    def test_multi_local_position_then_global_reconciliation(self):
        lib = LocalProofFake()
        session = Session(lib)
        req = session.open(
            [r"C:\a.mp4", r"C:\b.mp4"], seconds=0, phone_compare=True, local_proof=True
        )
        lib.complete(req.id)
        session.poll()
        self.assertEqual(session.snapshot().expected_sets, 30)
        lib.status.state = State.PAUSED
        lib.status.has_position, lib.status.position = 1, 20
        lib.marker, lib.local_sets = 1, 1
        snap = session.snapshot()
        self.assertEqual(
            (snap.position, snap.indexed_sets, snap.locally_verified_position), (20, 1, True)
        )
        self.assertIsNone(snap.provisional_position)
        self.assertIsNotNone(session.submit(Command.PLAY))
        lib.status.state, lib.status.position = State.ENDED, 29
        self.assertTrue(session.snapshot().locally_verified_position)
        lib.marker = 0
        with self.assertRaisesRegex(VideoError, "ABI_PHONE_COUNT"):
            session.snapshot()
        lib.status.indexed_sets, lib.local_sets = 30, 0
        self.assertFalse(session.snapshot().locally_verified_position)
        self.assertEqual(session.snapshot().position, 29)


class FastPreviewTests(unittest.TestCase):
    def test_legacy_opt_in_rejected_without_admission(self):
        lib = Fake()
        session = Session(lib)
        with self.assertRaisesRegex(VideoError, "FAST_PREVIEW_RUNTIME_UNAVAILABLE"):
            session.open([r"C:\a.mp4"], seconds=0, fast_preview=True)
        self.assertFalse(lib.requests)
        self.assertIsNotNone(session.open([r"C:\a.mp4"], seconds=0))

    def test_partial_exports_reject_explicit_opt_in(self):
        lib = PreviewFake()
        lib.pv_get_status_with_preview = None
        session = Session(lib)
        with self.assertRaisesRegex(VideoError, "FAST_PREVIEW_RUNTIME_UNAVAILABLE"):
            session.open([r"C:\a.mp4"], seconds=0, fast_preview=True)
        self.assertEqual(lib.preview_opens, 0)

    def test_provisional_position_and_play_gate(self):
        lib = PreviewFake()
        session = Session(lib)
        with self.assertRaises(ValueError):
            session.open([r"C:\a.mp4"], seconds=1, fast_preview=True)
        req = session.open([r"C:\a.mp4"], seconds=0, fast_preview=True)
        lib.complete(req.id)
        session.poll()
        self.assertEqual(lib.preview_opens, 1)
        self.assertEqual(session.snapshot().indexed_sets, 1)
        seek = session.submit(Command.SEEK, 20)
        lib.complete(seek.id)
        session.poll()
        lib.status.state = State.PAUSED
        lib.status.has_position = 1
        lib.status.position = 0
        lib.status.generation = 1
        lib.preview_marker, lib.preview_ordinal = 1, 20
        snap = session.snapshot()
        self.assertEqual((snap.position, snap.display_position, snap.indexed_sets), (0, 20, 1))
        for marker, ordinal in ((2, 20), (0, 20), (1, 30)):
            lib.preview_marker, lib.preview_ordinal = marker, ordinal
            with self.assertRaisesRegex(VideoError, "ABI_PROVISIONAL_POSITION"):
                session.snapshot()
        lib.preview_marker, lib.preview_ordinal = 1, 20
        play = session.submit(Command.PLAY)
        lib.complete(play.id)
        session.poll()
        lib.status.state = State.PLAYING
        lib.status.position, lib.status.indexed_sets = 20, 21
        lib.preview_marker, lib.preview_ordinal = 0, 0
        snap = session.snapshot()
        self.assertIsNone(snap.provisional_position)
        self.assertEqual(snap.display_position, 20)
        close = session.submit(Command.CLOSE)
        lib.complete(close.id)
        session.poll()
        self.assertIsNone(session.snapshot().provisional_position)
        session.open([r"C:\a.mp4"], seconds=0)
        self.assertEqual(lib.preview_opens, 1)


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.lib = Fake()
        self.session = Session(self.lib)

    def open(self):
        req = self.session.open([r"C:\video.mp4"], seconds=1)
        self.lib.complete(req.id)
        self.assertEqual(self.session.poll()[0].request, req)
        return req

    def test_aligned_open_seed_identity_and_reset(self):
        req = self.session.open(
            [r"C:\a.mp4", r"C:\b.mp4", r"C:\c.mp4"],
            seconds=3,
            frame_offsets=(0, 3, -2),
        )
        self.assertEqual(self.lib.offsets, (0, 3, -2))
        self.lib.complete(req.id)
        self.session.poll()
        snapshot = self.session.snapshot()
        self.assertEqual(snapshot.alignment_starts, (2, 5, 0))
        self.assertAlmostEqual(snapshot.alignment_seed_pts[1], 1 + 5 / 30)
        self.assertEqual(snapshot.expected_sets, 30)
        self.session.snapshot()
        self.assertEqual(self.lib.expected_queries, 1)
        close = self.session.submit(Command.CLOSE)
        self.lib.complete(close.id)
        self.session.poll()
        self.assertEqual(self.session.snapshot().alignment_starts, ())
        self.open()
        self.assertEqual(self.session.snapshot().alignment_starts, ())

    def test_aligned_open_arguments_rejected(self):
        for offsets in ((1, 2), (0,), (0, 301), (0, True), (0, -300, 1)):
            paths = [r"C:\a.mp4", r"C:\b.mp4", r"C:\c.mp4"][: len(offsets)]
            with self.assertRaises(ValueError):
                self.session.open(paths, seconds=1, frame_offsets=offsets)
        with self.assertRaises(ValueError):
            self.session.open([r"C:\a.mp4", r"C:\b.mp4"], seconds=0, frame_offsets=(0, 1))
        self.assertFalse(self.lib.requests)

    def test_foreign_poll_fault_latched_no_more_native_calls(self):
        self.lib.pv_poll_completion = Mock(side_effect=OSError("access violation 0x123"))
        self.lib.pv_get_status = Mock(wraps=self.lib.pv_get_status)
        self.lib.pv_request_shutdown = Mock(wraps=self.lib.pv_request_shutdown)
        for method in (
            self.session.poll,
            self.session.poll,
            self.session.snapshot,
            self.session.request_shutdown,
            self.session.try_destroy,
        ):
            with self.assertRaisesRegex(a.NativeCallFault, "^NATIVE_CALL_POLL_FAULT$"):
                method()
        self.lib.pv_poll_completion.assert_called_once()
        self.lib.pv_get_status.assert_not_called()
        self.lib.pv_request_shutdown.assert_not_called()
        self.assertEqual(self.lib.destroy_count, 0)

    def test_foreign_status_fault_latched(self):
        self.lib.pv_get_status = Mock(side_effect=OSError("access violation"))
        self.lib.pv_poll_completion = Mock(wraps=self.lib.pv_poll_completion)
        with self.assertRaisesRegex(a.NativeCallFault, "NATIVE_CALL_STATUS_FAULT"):
            self.session.snapshot()
        with self.assertRaisesRegex(a.NativeCallFault, "NATIVE_CALL_STATUS_FAULT"):
            self.session.poll()
        self.lib.pv_get_status.assert_called_once()
        self.lib.pv_poll_completion.assert_not_called()

    def test_runtime_latch_blocks_other_handles_and_new_sessions(self):
        runtime = Runtime(self.lib, Path("."))
        one, two = runtime.create_session(), runtime.create_session()
        self.lib.pv_create = Mock(wraps=self.lib.pv_create)
        self.lib.pv_get_status = Mock(side_effect=OSError("access violation"))
        self.lib.pv_poll_completion = Mock(wraps=self.lib.pv_poll_completion)
        with self.assertRaises(a.NativeCallFault):
            one.snapshot()
        with self.assertRaises(a.NativeCallFault):
            two.poll()
        with self.assertRaises(a.NativeCallFault):
            runtime.create_session()
        self.lib.pv_get_status.assert_called_once()
        self.lib.pv_poll_completion.assert_not_called()
        self.lib.pv_create.assert_not_called()

    def test_open_epoch_progressive_reopen(self):
        first = self.open()
        self.assertEqual(self.lib.opts.paths[0], r"C:\video.mp4")
        snap = self.session.snapshot()
        self.assertEqual((snap.state, snap.indexed_sets, snap.expected_sets), (State.READY, 1, 30))
        self.assertEqual(self.lib.expected_queries, 1)
        close = self.session.submit(Command.CLOSE)
        self.lib.complete(close.id)
        self.session.poll()
        second = self.open()
        self.assertEqual((first.session, first.epoch + 1), (second.session, second.epoch))
        self.assertNotEqual(second.session, Session(Fake()).snapshot().session)

    def test_busy_and_validation(self):
        self.lib.busy = True
        self.assertIsNone(self.session.open([r"C:\video.mp4"], seconds=1))
        self.assertEqual(self.session.snapshot().epoch, 0)
        self.lib.busy = False
        for paths, seconds in [(["relative.mp4"], 1), ([], 1), ([r"C:\a"], 601)]:
            with self.assertRaises(ValueError):
                self.session.open(paths, seconds=seconds)
        with self.assertRaises(ValueError):
            self.session.open([r"C:\a"], seconds=1, mode=Mode.RENDER)
        self.open()
        self.session.snapshot()
        with self.assertRaises(ValueError):
            self.session.submit(Command.SEEK, 30)

    def test_full_clip_only_single_progressive_source(self):
        with self.assertRaises(ValueError):
            self.session.open([r"C:\a", r"C:\b"], seconds=0)
        request = self.session.open([r"C:\phone.mp4"], seconds=0)
        self.assertIsNotNone(request)
        self.assertEqual(self.lib.opts.index_seconds, 0)

    def test_full_clip_actual_and_container_counts_are_immutable(self):
        request = self.session.open([r"C:\phone.mp4"], seconds=0)
        self.lib.complete(request.id)
        self.lib.status.indexed_sets = 30
        self.session.poll()
        snap = self.session.snapshot()
        self.assertEqual((snap.expected_sets, snap.container_sets), (30, 31))
        self.assertEqual(self.session.snapshot().container_sets, 31)
        self.assertEqual(self.lib.container_queries, 1)
        with self.assertRaises(ValueError):
            self.session.submit(Command.SEEK, 30)
        close = self.session.submit(Command.CLOSE)
        self.lib.complete(close.id)
        self.session.poll()
        self.assertIsNone(self.session.snapshot().container_sets)
        self.open()
        self.assertIsNone(self.session.snapshot().container_sets)

    def test_full_clip_rejects_invalid_count_or_large_shortfall(self):
        for indexed, container in ((0, 31), (31, 31), (30, 33), (30, 29)):
            with self.subTest(indexed=indexed, container=container):
                lib = Fake()
                lib.container_count = container
                session = Session(lib)
                request = session.open([r"C:\phone.mp4"], seconds=0)
                lib.complete(request.id)
                lib.status.indexed_sets = indexed
                session.poll()
                with self.assertRaisesRegex(VideoError, "ABI_FULL_CLIP_COUNT"):
                    session.snapshot()

    def test_full_clip_provisional_count_until_final_verified_row(self):
        request = self.session.open([r"C:\phone.mp4"], seconds=0)
        self.lib.complete(request.id)
        self.lib.status.indexed_sets = 1
        self.session.poll()
        ready = self.session.snapshot()
        self.assertEqual(
            (ready.expected_sets, ready.container_sets, ready.indexed_sets), (30, 31, 1)
        )
        self.lib.status.indexed_sets = 29
        self.lib.status.state = State.ENDED
        with self.assertRaisesRegex(VideoError, "ABI_FULL_CLIP_COUNT"):
            self.session.snapshot()
        self.lib.status.indexed_sets = 30
        self.assertEqual(self.session.snapshot().indexed_sets, 30)
        self.assertEqual(self.lib.container_queries, 1)

    def test_capacity_completion_order_and_shutdown(self):
        self.open()
        requests = [self.session.submit(Command.SEEK, i) for i in range(16)]
        self.assertIsNone(self.session.submit(Command.SEEK, 16))
        self.lib.complete(requests[2].id, Outcome.SUPERSEDED, b"SUPERSEDED")
        self.lib.complete(requests[0].id)
        done = self.session.poll(limit=2)
        self.assertEqual([x.request for x in done], [requests[2], requests[0]])
        self.assertEqual(done[0].outcome, Outcome.SUPERSEDED)
        self.session.request_shutdown()
        self.assertFalse(self.session.try_destroy())
        self.assertEqual(len(self.session.poll()), 14)
        self.assertTrue(self.session.try_destroy())
        self.assertTrue(self.session.try_destroy())
        self.assertEqual(self.lib.destroy_count, 1)
        with self.assertRaisesRegex(VideoError, "SESSION_DESTROYED"):
            self.session.snapshot()

    def test_cancel_open_and_thread_owner(self):
        req = self.session.open([r"C:\a"], seconds=2)
        errors = []

        def wrong_thread():
            try:
                self.session.snapshot()
            except VideoError as exc:
                errors.append(exc.code)

        thread = threading.Thread(target=wrong_thread)
        thread.start()
        thread.join()
        self.assertEqual(errors, ["SESSION_WRONG_THREAD"])
        self.session.request_shutdown()
        self.assertEqual(self.session.poll()[0].request, req)
        self.assertTrue(self.session.try_destroy())

    def test_fault_error_is_sanitized(self):
        req = self.session.open([r"C:\a"], seconds=1)
        self.lib.complete(req.id, Outcome.FAILED, b"cannot open C:\\secret.mp4")
        self.assertEqual(self.session.poll()[0].error, "NATIVE_ERROR")
        self.assertIsNone(self.session.snapshot().expected_sets)

    def test_seek_recovery_status_preserves_numeric_context(self):
        self.open()
        self.lib.status.state = State.FAULTED
        self.lib.status.error = (
            b"NAV_SEEK_OVERSHOT_OR_UNINDEXED src=3 target=362 expected_pts=153600 actual_pts=154112"
        )
        self.assertEqual(
            self.session.snapshot().error,
            "NAV_SEEK_OVERSHOT_OR_UNINDEXED src=3 target=362 expected_pts=153600 actual_pts=154112",
        )

    def test_strict_origin_gap_is_distinct_from_indexed_read_error(self):
        self.open()
        self.lib.status.state = State.FAULTED
        self.lib.status.error = (
            b"NAV_INDEX_ORIGIN_DISCONTINUITY src=1 target=362 "
            b"expected_pts=1085621 actual_pts=1085621"
        )
        self.assertEqual(
            self.session.snapshot().error,
            "NAV_INDEX_ORIGIN_DISCONTINUITY src=1 target=362 "
            "expected_pts=1085621 actual_pts=1085621",
        )

    def test_seek_recovery_completion_preserves_known_decoder_cause(self):
        self.open()
        req = self.session.submit(Command.SEEK, 6)
        self.lib.complete(
            req.id,
            Outcome.FAILED,
            b"NAV_SEEK_DECODE_FAILED:decoder receive failure src=4 target=6 "
            b"expected_pts=100 actual_pts=none",
        )
        self.assertEqual(
            self.session.poll()[0].error,
            "NAV_SEEK_DECODE_FAILED: DECODER_RECEIVE_FAILED src=4 target=6 "
            "expected_pts=100 actual_pts=none",
        )

    def test_seek_recovery_does_not_expose_paths_or_truncated_numbers(self):
        self.open()
        self.lib.status.state = State.FAULTED
        self.lib.status.error = (
            b"NAV_ORIGIN_REOPEN_FAILED:cannot open C:\\secret.mp4 "
            b"src=2 target=7 expected_pts=100 actual_pts=none"
        )
        self.assertEqual(
            self.session.snapshot().error,
            "NAV_ORIGIN_REOPEN_FAILED: NATIVE_DETAIL_REDACTED src=2 target=7 "
            "expected_pts=100 actual_pts=none",
        )
        self.lib.status.error = (
            b"NAV_SEEK_DISCONTINUITY src=2 target=7 expected_pts=100 actual_pts=C:\\secret.mp4"
        )
        self.assertEqual(
            self.session.snapshot().error, "NAV_SEEK_DISCONTINUITY CONTEXT_UNAVAILABLE"
        )
        raw = (
            b"NAV_ORIGIN_REOPEN_FAILED:shared D3D11VA device reference src=4 target=17999 "
            b"expected_pts=9223372036854775807 actual_pts=-9223372036854775808"
        )
        self.assertGreater(len(raw), 127)
        self.lib.status.error = raw[:127]
        self.assertEqual(
            self.session.snapshot().error,
            "NAV_ORIGIN_REOPEN_FAILED: D3D11VA_DEVICE_REFERENCE_FAILED "
            "src=4 target=17999 PTS_CONTEXT_UNAVAILABLE",
        )

    def test_network_source_lock_diagnostic_is_path_free(self):
        self.open()
        self.lib.status.state = State.FAULTED
        error = b"NAV_INDEX_SOURCE_LOCK src=2 phase=before stage=open win32=32 drive=4"
        self.lib.status.error = error
        self.assertEqual(self.session.snapshot().error, error.decode("ascii"))
        self.lib.status.error = b"NAV_INDEX_SOURCE_LOCK src=2 phase=before stage=C:\\private"
        self.assertEqual(self.session.snapshot().error, "NAV_INDEX_SOURCE_LOCK CONTEXT_UNAVAILABLE")

    def test_recovery_counters_and_attempt_context(self):
        self.open()
        self.assertIsNone(self.session.snapshot().recovery_counts)

        def counts(_handle, gap, reopen, seal):
            gap._obj.value, reopen._obj.value, seal._obj.value = 1, 2, 3
            return 0

        self.lib.pv_get_recovery_counts = counts
        self.lib.status.state = State.FAULTED
        self.lib.status.error = (
            b"NAV_SEEK_DISCONTINUITY src=1 target=362 prev=360 attempt=3 "
            b"expected_pts=1085621 actual_pts=1085621"
        )
        snap = self.session.snapshot()
        self.assertEqual(snap.recovery_counts, (1, 2, 3))
        self.assertEqual(
            snap.error,
            "NAV_SEEK_DISCONTINUITY src=1 target=362 prev=360 attempt=3 "
            "expected_pts=1085621 actual_pts=1085621",
        )

    def test_fixed_native_operation_label_is_preserved(self):
        req = self.session.open([r"C:\a"], seconds=1)
        self.lib.complete(req.id, Outcome.FAILED, b"metadata preflight rejected")
        self.assertEqual(self.session.poll()[0].error, "METADATA_PREFLIGHT_REJECTED")

    def test_play_requires_observed_seek_position(self):
        self.open()
        seek = self.session.submit(Command.SEEK, 5)
        with self.assertRaisesRegex(VideoError, "PLAY_REQUIRES_ACCEPTED_SEEK"):
            self.session.submit(Command.PLAY)
        self.lib.complete(seek.id)
        self.session.poll()
        with self.assertRaisesRegex(VideoError, "PLAY_REQUIRES_ACCEPTED_SEEK"):
            self.session.submit(Command.PLAY)
        self.lib.status.state = State.PAUSED
        self.lib.status.has_position = 1
        self.lib.status.position = 5
        self.lib.status.generation = 1
        self.assertIsNotNone(self.session.submit(Command.PLAY))

    def test_invalid_completion_rejected(self):
        req = self.session.open([r"C:\a"], seconds=1)
        self.lib.complete(req.id)
        self.lib.done[0].request_id = 999
        with self.assertRaisesRegex(VideoError, "ABI_COMPLETION_IDENTITY"):
            self.session.poll()


if __name__ == "__main__":
    unittest.main()
