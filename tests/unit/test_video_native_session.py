import ctypes as c
import threading
import unittest
from collections import deque

from pixelscope.video import Command, Mode, Outcome, State, VideoError
from pixelscope.video import _abi as a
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

    def pv_request_shutdown(self, handle):
        for rid in list(self.requests):
            self.complete(rid, Outcome.CANCELLED)
        self.status.state = State.STOPPED
        return 0

    def pv_destroy(self, handle):
        self.destroy_count += 1
        return 0


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.lib = Fake()
        self.session = Session(self.lib)

    def open(self):
        req = self.session.open([r"C:\video.mp4"], seconds=1)
        self.lib.complete(req.id)
        self.assertEqual(self.session.poll()[0].request, req)
        return req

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
