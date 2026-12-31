import unittest
from dataclasses import replace
from unittest.mock import Mock

from pixelscope.video import Command, Completion, Mode, Outcome, Request, Snapshot, State
from pixelscope.video._abi import NativeCallFault
from pixelscope.video.playback import Playback
from pixelscope.video.session import Session


def snapshot(state=State.READY, **changes):
    return replace(
        Snapshot(
            session=1,
            epoch=1,
            state=state,
            renderer_attached=True,
            position=None,
            target=None,
            width=3840,
            height=2160,
            fps=30.0,
            indexed_sets=1,
            expected_sets=1800,
            generation=0,
            accepted=0,
            play_sets=0,
            play_accepted=0,
            play_presented=0,
            play_dropped=0,
            queue_peak_sets=0,
            play_wall_s=0,
            pending_commands=0,
            pending_completions=0,
            outstanding_commands=0,
            active_request_id=0,
            last_completed_id=0,
            error=None,
        ),
        **changes,
    )


class PlaybackTests(unittest.TestCase):
    def setUp(self):
        self.session = Mock(spec=Session)
        self.session.poll.return_value = ()
        self.session.try_destroy.return_value = False
        self.session.snapshot.return_value = snapshot()
        self.open_request = Request(1, 1, 1, Command.OPEN)
        self.session.open.return_value = self.open_request
        self.playback = Playback(self.session)
        self.playback.open(("C:\\a.mp4",), 60, 123)

    def complete_open(self):
        self.session.poll.return_value = (Completion(self.open_request, Outcome.OK, None),)
        self.playback.tick()
        self.session.poll.return_value = ()

    def test_open_render_and_first_play_no_implicit_seek(self):
        self.session.open.assert_called_once_with(
            ("C:\\a.mp4",), seconds=60, mode=Mode.RENDER, cache_mib=128, hwnd=123
        )
        self.assertFalse(self.playback.interactive)
        self.complete_open()
        self.assertTrue(self.playback.interactive)
        self.assertIsNone(self.playback.snapshot.position)
        self.assertIsNotNone(self.playback.open_ms)
        play_request = Request(1, 1, 2, Command.PLAY)
        self.session.submit.return_value = play_request
        self.playback.submit(Command.PLAY)
        self.session.submit.assert_called_once_with(Command.PLAY, 0)
        self.session.poll.return_value = (Completion(play_request, Outcome.OK, None),)
        self.session.snapshot.return_value = snapshot(State.PLAYING, position=0, play_presented=1)
        self.playback.tick()
        self.assertIsNotNone(self.playback.first_present_ms)

    def test_resume_first_present_uses_new_cumulative_count(self):
        self.complete_open()
        self.session.snapshot.return_value = snapshot(State.PAUSED, position=10, play_presented=8)
        self.playback.tick()
        self.playback.first_present_ms = 42.0
        request = Request(1, 1, 2, Command.PLAY)
        self.session.submit.return_value = request
        self.playback.submit(Command.PLAY)
        self.assertIsNone(self.playback.first_present_ms)
        self.session.poll.return_value = (Completion(request, Outcome.OK, None),)
        self.session.snapshot.return_value = snapshot(State.PLAYING, position=10, play_presented=8)
        self.playback.tick()
        self.assertIsNone(self.playback.first_present_ms)
        self.session.poll.return_value = ()
        self.session.snapshot.return_value = snapshot(State.PLAYING, position=11, play_presented=9)
        self.playback.tick()
        self.assertIsNotNone(self.playback.first_present_ms)

    def enable_primed_viewer(self):
        self.playback = Playback(self.session, prime_first_frame=True)
        self.playback.open(("C:\\a.mp4",), 60, 123)
        seek = Request(1, 1, 2, Command.SEEK)
        self.session.submit.return_value = seek
        self.complete_open()
        self.assertTrue(self.playback.priming)
        self.assertFalse(self.playback.interactive)
        self.session.submit.assert_not_called()
        self.playback.tick()  # Viewer has now had a tick to fit native surface geometry.
        return seek

    def test_viewer_primes_first_frame_and_waits_for_actual_acceptance(self):
        seek = self.enable_primed_viewer()
        self.session.submit.assert_called_once_with(Command.SEEK, 0)
        self.assertTrue(self.playback.priming)
        self.assertFalse(self.playback.interactive)
        self.playback.submit(Command.PLAY)
        self.session.poll.return_value = (Completion(seek, Outcome.OK, None),)
        self.session.snapshot.return_value = snapshot(State.SEEKING, target=0, generation=1)
        self.playback.tick()
        self.assertFalse(self.playback.interactive)
        self.assertIsNone(self.playback.first_frame_ms)
        self.session.poll.return_value = ()
        self.session.snapshot.return_value = snapshot(State.PAUSED, position=0, generation=0)
        self.playback.tick()
        self.assertTrue(self.playback.priming)  # stale generation
        self.session.snapshot.return_value = snapshot(State.PAUSED, position=0, generation=1)
        self.playback.tick()
        self.assertTrue(self.playback.interactive)
        self.assertFalse(self.playback.priming)
        self.assertIsNotNone(self.playback.first_frame_ms)
        self.assertIsNone(self.playback.last_seek_ms)
        self.session.submit.assert_called_once_with(Command.SEEK, 0)
        play = Request(1, 1, 3, Command.PLAY)
        self.session.submit.return_value = play
        self.playback.submit(Command.PLAY)
        self.session.poll.return_value = (Completion(play, Outcome.OK, None),)
        self.session.snapshot.return_value = snapshot(State.PLAYING, position=1, play_presented=1)
        self.playback.tick()
        self.assertIsNotNone(self.playback.first_present_ms)

    def test_close_during_prime_drains_and_never_presents_again(self):
        seek = self.enable_primed_viewer()
        self.playback.close()
        self.assertFalse(self.playback.priming)
        self.session.poll.return_value = (Completion(seek, Outcome.CANCELLED, None),)
        self.session.try_destroy.return_value = True
        self.playback.tick()
        self.assertTrue(self.playback.destroyed)
        self.assertIsNone(self.playback.first_frame_ms)
        self.session.submit.assert_called_once_with(Command.SEEK, 0)

    def test_failed_prime_drains_without_enabling_controls(self):
        seek = self.enable_primed_viewer()
        self.session.poll.return_value = (Completion(seek, Outcome.FAILED, "PRIME_FAILURE"),)
        self.playback.tick()
        self.assertTrue(self.playback.closing)
        self.assertFalse(self.playback.interactive)
        self.assertEqual(self.playback.error, "PRIME_FAILURE")
        self.session.request_shutdown.assert_called_once()

    def test_seek_completion_not_position_and_play_gate(self):
        self.complete_open()
        seek = Request(1, 1, 2, Command.SEEK)
        self.session.submit.return_value = seek
        self.playback.submit(Command.SEEK, 120)
        self.session.poll.return_value = (Completion(seek, Outcome.OK, None),)
        self.session.snapshot.return_value = snapshot(State.SEEKING, target=120, generation=1)
        self.playback.tick()
        self.playback.submit(Command.PLAY)
        self.assertEqual(self.session.submit.call_count, 1)
        self.assertFalse(self.playback.interactive)
        self.assertIsNone(self.playback.last_seek_ms)
        self.session.poll.return_value = ()
        self.session.snapshot.return_value = snapshot(State.PAUSED, position=120, generation=1)
        self.playback.tick()
        self.assertTrue(self.playback.interactive)
        self.assertIsNotNone(self.playback.last_seek_ms)
        self.assertEqual(self.playback.last_seek_kind, "jump, unverified")
        self.session.submit.return_value = Request(1, 1, 3, Command.PLAY)
        self.playback.submit(Command.PLAY)
        self.assertEqual(self.session.submit.call_count, 2)

    def test_preview_open_seek_generation_step_and_reconcile(self):
        self.session.open.reset_mock()
        self.playback = Playback(self.session, prime_first_frame=True)
        self.playback.open(("C:\\a.mp4",), 0, 123, fast_preview=True)
        self.session.open.assert_called_once_with(
            ("C:\\a.mp4",),
            seconds=0,
            mode=Mode.RENDER,
            cache_mib=128,
            hwnd=123,
            frame_offsets=None,
            fast_preview=True,
        )
        seed = Request(1, 1, 2, Command.SEEK)
        self.session.submit.return_value = seed
        self.complete_open()
        self.playback.tick()
        self.session.poll.return_value = (Completion(seed, Outcome.OK, None),)
        self.session.snapshot.return_value = snapshot(
            State.PAUSED, position=None, provisional_position=0, generation=1
        )
        self.playback.tick()
        self.assertTrue(self.playback.priming)
        self.session.poll.return_value = ()
        self.session.snapshot.return_value = snapshot(State.PAUSED, position=0, generation=1)
        self.playback.tick()
        self.assertTrue(self.playback.interactive)

        seek = Request(1, 1, 3, Command.SEEK)
        self.session.submit.return_value = seek
        self.playback.submit(Command.SEEK, 900)
        self.session.poll.return_value = (Completion(seek, Outcome.OK, None),)
        self.session.snapshot.return_value = snapshot(
            State.PAUSED, position=0, provisional_position=900, generation=1
        )
        self.playback.tick()
        self.assertFalse(self.playback.interactive)  # stale generation
        self.session.poll.return_value = ()
        self.session.snapshot.return_value = snapshot(
            State.PAUSED, position=0, provisional_position=900, generation=2
        )
        self.playback.tick()
        self.assertTrue(self.playback.interactive)
        self.assertEqual(self.playback.snapshot.position, 0)
        self.assertEqual(self.playback.snapshot.indexed_sets, 1)
        self.assertEqual(self.playback.last_seek_kind, "jump, unverified, preview")

        step = Request(1, 1, 4, Command.SEEK)
        self.session.submit.return_value = step
        self.playback.submit(Command.SEEK, 899)
        self.session.poll.return_value = (Completion(step, Outcome.OK, None),)
        self.session.snapshot.return_value = snapshot(
            State.PAUSED, position=0, provisional_position=899, generation=3
        )
        self.playback.tick()
        self.assertEqual(self.playback.last_seek_kind, "previous, unverified, preview")
        play = Request(1, 1, 5, Command.PLAY)
        self.session.submit.return_value = play
        self.playback.submit(Command.PLAY)
        self.session.poll.return_value = (Completion(play, Outcome.OK, None),)
        self.session.snapshot.return_value = snapshot(
            State.PLAYING, position=0, provisional_position=899, generation=4
        )
        self.playback.tick()
        self.assertTrue(self.playback.interactive)  # pause/stop during native prefill
        self.assertIsNone(self.playback.first_present_ms)
        pause = Request(1, 1, 6, Command.PAUSE)
        self.session.submit.return_value = pause
        self.playback.submit(Command.PAUSE)
        self.session.poll.return_value = (Completion(pause, Outcome.OK, None),)
        self.session.snapshot.return_value = snapshot(
            State.PAUSED, position=0, provisional_position=899, generation=5
        )
        self.playback.tick()
        self.assertEqual(self.playback.snapshot.display_position, 899)
        self.session.poll.return_value = ()
        self.session.snapshot.return_value = snapshot(
            State.PAUSED, position=899, indexed_sets=900, generation=6
        )
        self.playback.tick()
        self.assertIsNone(self.playback.snapshot.provisional_position)
        self.assertEqual(self.playback.snapshot.display_position, 899)

    def test_legacy_controller_does_not_accept_provisional_seek(self):
        self.complete_open()
        seek = Request(1, 1, 2, Command.SEEK)
        self.session.submit.return_value = seek
        self.playback.submit(Command.SEEK, 50)
        self.session.poll.return_value = (Completion(seek, Outcome.OK, None),)
        self.session.snapshot.return_value = snapshot(
            State.PAUSED, position=0, provisional_position=50, generation=1
        )
        self.playback.tick()
        self.assertFalse(self.playback.interactive)
        self.assertEqual(self.playback.seek_target, 50)

    def test_close_opening_drains_before_destroy(self):
        self.playback.close()
        self.playback.close()
        self.session.request_shutdown.assert_called_once()
        self.playback.tick()
        self.assertFalse(self.playback.destroyed)
        self.session.poll.return_value = (
            Completion(self.open_request, Outcome.CANCELLED, "CANCELLED"),
        )
        self.session.try_destroy.return_value = True
        self.playback.tick()
        self.assertTrue(self.playback.destroyed)
        self.assertIsNone(self.playback.error)
        self.playback.tick()
        self.assertEqual(self.session.poll.call_count, 2)

    def test_failed_open_and_fault_close(self):
        self.session.poll.return_value = (
            Completion(self.open_request, Outcome.FAILED, "INVALID_SOURCE"),
        )
        self.playback.tick()
        self.assertTrue(self.playback.closing)
        self.assertEqual(self.playback.error, "INVALID_SOURCE")
        self.session.request_shutdown.assert_called_once()

    def test_busy_submit_no_pending_or_false_seek(self):
        self.complete_open()
        self.session.submit.return_value = None
        self.playback.submit(Command.SEEK, 10)
        self.assertIsNone(self.playback.pending)
        self.assertIsNone(self.playback.seek_target)
        self.assertTrue(self.playback.interactive)

    def test_foreign_poll_fault_quarantines_no_retry(self):
        self.session.poll.side_effect = NativeCallFault("NATIVE_CALL_POLL_FAULT")
        self.playback.tick()
        self.assertTrue(self.playback.faulted)
        self.assertFalse(self.playback.interactive)
        self.assertEqual(self.playback.error, "NATIVE_CALL_POLL_FAULT")
        for _ in range(100):
            self.playback.tick()
            self.playback.close()
            self.playback.submit(Command.PLAY)
        self.session.poll.assert_called_once()
        self.session.request_shutdown.assert_not_called()
        self.session.try_destroy.assert_not_called()
        self.session.snapshot.assert_not_called()
        self.session.submit.assert_not_called()

    def test_foreign_shutdown_fault_quarantines_without_poll(self):
        self.session.request_shutdown.side_effect = NativeCallFault("NATIVE_CALL_SHUTDOWN_FAULT")
        self.playback.close()
        self.playback.tick()
        self.playback.close()
        self.assertTrue(self.playback.faulted)
        self.session.request_shutdown.assert_called_once()
        self.session.poll.assert_not_called()

    def test_fault_during_play_drains(self):
        self.complete_open()
        self.session.snapshot.return_value = snapshot(State.FAULTED, error="LATE_INPUT_FAULT")
        self.playback.tick()
        self.assertEqual(self.playback.error, "LATE_INPUT_FAULT")
        self.assertTrue(self.playback.closing)


if __name__ == "__main__":
    unittest.main()
