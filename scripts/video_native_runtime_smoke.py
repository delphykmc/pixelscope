"""Owner-only real DLL SW decode diagnostic; no GPU presentation claim."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from pixelscope.video import Command, Outcome, State, VideoError, load_runtime
from pixelscope.video._abi import NativeCallFault
from pixelscope.video.runtime import stage_owner_runtime


def wait(predicate, timeout=60):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.005)
    raise VideoError("SMOKE_TIMEOUT")


def require(condition, code):
    if not condition:
        raise VideoError(code)


def run(runtime, video, seconds, additional_videos=(), frame_offsets=None, phone_compare=False):
    videos = (video, *additional_videos)
    require(1 <= len(videos) <= 4, "SMOKE_SOURCE_COUNT")
    require(seconds > 0 or len(videos) == 1 or phone_compare, "SMOKE_MULTI_REQUIRES_PREFIX")
    require(not phone_compare or len(videos) >= 2, "SMOKE_PHONE_SOURCE_COUNT")
    session = runtime.create_session()
    results = {"stream_count": len(videos), "phone_compare": phone_compare}

    def open_sources(paths):
        extra = {"phone_compare": True} if phone_compare else {}
        return session.open(paths, seconds=seconds, frame_offsets=frame_offsets, **extra)

    def command(request, allowed=(Outcome.OK,), timeout=60):
        require(request is not None, "SMOKE_BUSY")

        def completion():
            for done in session.poll():
                require(done.request == request, "SMOKE_COMPLETION_IDENTITY")
                require(done.outcome in allowed, done.error or "SMOKE_COMPLETION_OUTCOME")
                return done
            return None

        return wait(completion, timeout=timeout)

    def shutdown():
        session.request_shutdown()

        def drain():
            session.poll()
            return session.try_destroy()

        wait(drain)

    try:
        initial = session.snapshot()
        require(
            initial.state == State.CLOSED and not initial.renderer_attached, "SMOKE_INITIAL_STATUS"
        )
        results["initial_state"] = initial.state.name
        first = open_sources(videos)
        command(first, timeout=660 if seconds == 0 else 60)
        ready = session.snapshot()
        require(
            ready.state == State.READY
            and ready.indexed_sets in ((1, ready.expected_sets) if seconds == 0 else (1,))
            and ready.expected_sets is not None
            and ready.expected_sets > 0,
            "SMOKE_PROGRESSIVE_READY",
        )
        results["expected_sets"] = ready.expected_sets
        results["ready_indexed"] = ready.indexed_sets
        if frame_offsets is not None:
            results["alignment_starts"] = ready.alignment_starts
            results["alignment_seed_pts"] = ready.alignment_seed_pts
        if seconds == 0 and not phone_compare:
            require(ready.container_sets is not None, "SMOKE_CONTAINER_COUNT")
            results["container_sets"] = ready.container_sets
        ordinal = min(15, ready.expected_sets - 1)
        command(session.submit(Command.SEEK, ordinal))

        def positioned(target):
            snap = session.snapshot()
            return snap.state == State.PAUSED and snap.position == target

        wait(lambda: positioned(ordinal))
        command(session.submit(Command.SEEK, 0))
        wait(lambda: positioned(0))
        command(session.submit(Command.PLAY))

        def ended():
            snap = session.snapshot()
            if snap.state == State.FAULTED:
                raise VideoError(snap.error or "SMOKE_FAULTED")
            return snap if snap.state == State.ENDED else None

        final = wait(ended, timeout=660 if seconds == 0 else seconds + 60)
        require(
            final.position == ready.expected_sets - 1
            and final.indexed_sets == ready.expected_sets
            and final.play_presented == 0,
            "SMOKE_SW_END",
        )
        results["sw_end_position"] = final.position
        results["sw_presented"] = final.play_presented
        results["sw_play_sets"] = final.play_sets
        results["sw_play_accepted"] = final.play_accepted
        results["sw_play_dropped"] = final.play_dropped
        # Frame zero was already accepted by SEEK; PLAY resumes at the next
        # frame (or replays zero for a single-frame clip).
        resumed_sets = max(1, ready.expected_sets - 1)
        require(
            final.play_sets == final.play_accepted == resumed_sets and final.play_dropped == 0,
            "SMOKE_SW_SET_ACCOUNTING",
        )
        if len(videos) > 1:
            # From ENDED, a second PLAY begins at zero. Check the entire
            # prefix independently of the prior accepted seek.
            command(session.submit(Command.PLAY))
            replay = wait(ended, timeout=660 if seconds == 0 else seconds + 60)
            results["sw_replay_sets"] = replay.play_sets - final.play_sets
            results["sw_replay_accepted"] = replay.play_accepted - final.play_accepted
            require(
                results["sw_replay_sets"] == results["sw_replay_accepted"] == ready.expected_sets
                and replay.position == ready.expected_sets - 1
                and replay.play_dropped == 0
                and replay.play_presented == 0,
                "SMOKE_SW_REPLAY_ACCOUNTING",
            )
        command(session.submit(Command.CLOSE))
        require(session.snapshot().state == State.CLOSED, "SMOKE_CLOSE")
        second = open_sources(videos)
        command(second, timeout=660 if seconds == 0 else 60)
        require(second.epoch == first.epoch + 1, "SMOKE_REOPEN_EPOCH")
        command(session.submit(Command.CLOSE))
        # OPEN failure is explicitly returned; no real missing media is created.
        missing = str(
            Path(video).with_name("pixelscope-nonexistent-" + str(time.time_ns()) + ".mp4")
        )
        rejected = command(
            open_sources((*videos[:-1], missing)),
            (Outcome.FAILED, Outcome.REJECTED),
        )
        results["invalid_open_outcome"] = rejected.outcome.name
        command(session.submit(Command.CLOSE))
        # Shutdown immediately after admission: OPEN may complete or cancel.
        pending = open_sources(videos)
        require(pending is not None, "SMOKE_BUSY")
        session.request_shutdown()
        cancelled = command(pending, (Outcome.OK, Outcome.CANCELLED))
        results["shutdown_open_outcome"] = cancelled.outcome.name
        wait(session.try_destroy)
        results["destroyed"] = True
        results["pass"] = True
        return results
    except NativeCallFault:
        # No foreign cleanup after an access violation; process exit owns reclamation.
        raise
    except BaseException as exc:
        # A cleanup failure must not replace the original diagnostic.
        try:
            shutdown()
        except (VideoError, OSError):
            if isinstance(exc, VideoError):
                raise VideoError(f"{exc.code}_CLEANUP_FAILED") from None
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--runtime-dir", type=Path, required=True)
    parser.add_argument(
        "--bridge", type=Path, help="Stage pinned bridge + SDK into a new directory"
    )
    parser.add_argument(
        "--video",
        type=Path,
        action="append",
        required=True,
        help="Source path; repeat for up to four synchronized SDR videos",
    )
    parser.add_argument("--seconds", type=int, default=1)
    parser.add_argument(
        "--offset", type=int, action="append", help="One signed frame offset per source"
    )
    parser.add_argument(
        "--qt-first", action="store_true", help="Create QApplication before DLL load"
    )
    parser.add_argument(
        "--phone-compare", action="store_true", help="Unequal-length ordinal comparison"
    )
    args = parser.parse_args()
    app = None
    if args.qt_first:
        from PySide6.QtWidgets import QApplication

        app = QApplication([])
    try:
        if args.bridge is not None:
            stage_owner_runtime(args.bridge, args.archive, args.runtime_dir)
        if app is not None:
            from concurrent.futures import ThreadPoolExecutor

            with ThreadPoolExecutor(max_workers=1) as executor:
                runtime = executor.submit(load_runtime, args.runtime_dir, args.archive).result()
        else:
            runtime = load_runtime(args.runtime_dir, args.archive)
        videos = tuple(str(path.absolute()) for path in args.video)
        offsets = None if args.offset is None else tuple(args.offset)
        result = run(runtime, videos[0], args.seconds, videos[1:], offsets, args.phone_compare)
        if app is not None:
            result["qt_first"] = True
    except (VideoError, OSError, ValueError) as exc:
        print(
            json.dumps(
                {
                    "pass": False,
                    "error": exc.code if isinstance(exc, VideoError) else "SMOKE_INPUT_OR_IO",
                }
            )
        )
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
