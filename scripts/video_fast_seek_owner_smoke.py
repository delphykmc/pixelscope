"""Owner-only real Qt + pinned D3D11 DLL fast-seek smoke; use 1–4 distinct eligible MP4 sources."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from pixelscope.video import State, VideoError


def require(condition, code):
    if not condition:
        raise VideoError(code)


def recovery_metrics(snap):
    if snap.recovery_counts is None:
        return None
    gap, reopen, seal = snap.recovery_counts
    return {"indexed_gap_reads": gap, "origin_reopens": reopen, "origin_seals": seal}


def run(app, viewer, videos, report, seconds=0, recovery_cycles=0):
    def wait(predicate, timeout=60):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            app.processEvents()
            if viewer._error is not None:
                raise VideoError("VIEWER_NATIVE_ERROR", viewer._error)
            playback = viewer._playback
            if playback and playback.snapshot is not None:
                snap = playback.snapshot
                report["last_observed"] = {
                    "state": snap.state.name,
                    "position": snap.position,
                    "target": snap.target,
                    "generation": snap.generation,
                    "indexed_sets": snap.indexed_sets,
                    "play_presented": snap.play_presented,
                    "recovery_counts": recovery_metrics(snap),
                }
                if playback.interactive and predicate(snap):
                    return snap
            time.sleep(0.002)
        raise VideoError("FAST_SEEK_SMOKE_TIMEOUT")

    viewer.phone_compare.setChecked(len(videos) > 1)
    viewer.prefix.setValue(seconds)
    viewer.fast_seek.setChecked(True)
    viewer.show()
    start = time.monotonic()
    viewer.open_paths(tuple(str(video) for video in videos), seconds)
    seed = wait(lambda s: s.state == State.PAUSED and s.position == 0)
    require(seed.provisional_position is None, "FAST_SEEK_SEED_NOT_VERIFIED")
    require(seed.expected_sets is not None and seed.expected_sets >= 30, "CLIP_TOO_SHORT")
    report["first_frame_ms"] = (time.monotonic() - start) * 1000
    target = seed.expected_sets * 3 // 4
    report["target"] = target
    report["seed_indexed"] = seed.indexed_sets

    def seek_to(ordinal, action):
        start = time.monotonic()
        action()
        snap = wait(lambda s: s.state == State.PAUSED and s.display_position == ordinal)
        require(viewer.timeline.value() == ordinal, "FAST_SEEK_TIMELINE_POSITION")
        return snap, (time.monotonic() - start) * 1000

    if recovery_cycles:
        # Stability test, not fast-seek qualification. A verified fallback
        # must remain operable so we deliberately do not require local proof.
        require(seed.recovery_counts is not None, "RECOVERY_COUNTERS_RUNTIME_REQUIRED")
        report["recovery"] = []
        report["expected_sets"] = seed.expected_sets
        report["completed_cycles"] = 0

        def play_pause(snap, item):
            item["before_resume_recovery_counts"] = recovery_metrics(snap)
            item["stage"] = "resume"
            start = time.monotonic()
            viewer.play_button.click()
            playing = wait(
                lambda s: s.state == State.PLAYING
                and s.play_presented > snap.play_presented
                and s.position is not None
                and s.position < seed.expected_sets - 1
            )
            item["resume_ms"] = (time.monotonic() - start) * 1000
            require(playing.position > snap.position, "RECOVERY_RESUME_POSITION")
            item["presented_position"] = playing.position
            item["play_dropped"] = playing.play_dropped
            item["after_resume_recovery_counts"] = recovery_metrics(playing)
            item["stage"] = "pause"
            viewer.play_button.click()
            return wait(lambda s: s.state == State.PAUSED)

        report["initial_play"] = {}
        paused = play_pause(seed, report["initial_play"])
        report["initial_play"]["stage"] = "complete"
        for cycle in range(recovery_cycles):
            # Exercise idle advancement while paused, including exact frontier+1.
            dwell = cycle % 6
            until = time.monotonic() + dwell
            while time.monotonic() < until:
                app.processEvents()
                if viewer._error is not None:
                    raise VideoError("VIEWER_NATIVE_ERROR", viewer._error)
                time.sleep(0.002)
            paused = wait(lambda s: s.state == State.PAUSED)
            frontier = paused.indexed_sets
            boundary = cycle % 3 == 0 and frontier + 1 < seed.expected_sets - 2
            ordinal = (
                frontier + 1 if boundary else seed.expected_sets * (3 if cycle % 2 == 0 else 1) // 4
            )
            if paused.position == ordinal:
                ordinal += 1
            item = {
                "cycle": cycle + 1,
                "target": ordinal,
                "stage": "seek",
                "pause_dwell_s": dwell,
                "frontier_at_request": frontier,
                "frontier_adjacent": boundary,
                "before_seek_recovery_counts": recovery_metrics(paused),
            }
            report["recovery"].append(item)
            snap, latency = seek_to(
                ordinal, lambda ordinal=ordinal: viewer.timeline.setValue(ordinal)
            )
            require(
                snap.position == ordinal and snap.provisional_position is None, "RECOVERY_POSITION"
            )
            item.update(
                seek_ms=latency,
                indexed_sets=snap.indexed_sets,
                local=snap.locally_verified_position,
                recovery_counts=recovery_metrics(snap),
            )
            paused = play_pause(snap, item)
            item["stage"] = "complete"
            report["completed_cycles"] = cycle + 1
        report["recovery_counts"] = recovery_metrics(paused)
        viewer.stop_button.click()
        wait(lambda s: s.state == State.READY and s.position is None)
        return

    far, latency = seek_to(target, lambda: viewer.timeline.setValue(target))
    report["seek_ms"] = latency
    report["seek_indexed"] = far.indexed_sets
    report["seek_verified_position"] = far.position
    report["seek_locally_verified"] = far.locally_verified_position
    # An ordinary verified fallback is safe, but is not proof of GPU fast seek.
    require(far.position == target and far.provisional_position is None, "LOCAL_SEEK_POSITION")
    require(far.locally_verified_position and far.indexed_sets <= target, "LOCAL_SEEK_FELL_BACK")
    prior, latency = seek_to(target - 1, viewer.previous_button.click)
    report["previous_ms"] = latency
    report["previous_local"] = prior.locally_verified_position
    after, latency = seek_to(target, viewer.next_button.click)
    report["next_ms"] = latency

    report["before_play_indexed"] = after.indexed_sets
    report["before_play_local"] = after.locally_verified_position
    start = time.monotonic()
    viewer.play_button.click()
    playing = wait(
        lambda s: s.state in (State.PLAYING, State.ENDED)
        and s.provisional_position is None
        and s.position is not None
        and s.position >= target + 1
        and s.play_presented > after.play_presented
    )
    report["first_present_ms"] = (time.monotonic() - start) * 1000
    report["play_presented"] = playing.play_presented
    report["play_dropped"] = playing.play_dropped
    report["play_indexed"] = playing.indexed_sets
    report["play_local"] = playing.locally_verified_position
    require(
        playing.locally_verified_position or playing.position < playing.indexed_sets,
        "LOCAL_PLAY_NOT_PROVEN",
    )
    latency_limit = 300 if len(videos) == 1 else 500
    report["first_present_target_met"] = report["first_present_ms"] <= latency_limit
    # User sequence: select a distant frame while playing, then resume.
    back = max(2, seed.expected_sets // 2)
    moved, latency = seek_to(back, lambda: viewer.timeline.setValue(back))
    report["back_seek_ms"] = latency
    start = time.monotonic()
    viewer.play_button.click()
    play_states = (State.PLAYING, State.ENDED)
    resumed = wait(lambda s: s.state in play_states and s.play_presented > moved.play_presented)
    report["resume_first_present_ms"] = (time.monotonic() - start) * 1000
    report["resume_indexed"] = resumed.indexed_sets
    report["resume_target_met"] = report["resume_first_present_ms"] <= latency_limit
    viewer.stop_button.click()
    stopped = wait(lambda s: s.state == State.READY and s.position is None)
    require(
        stopped.provisional_position is None and not stopped.locally_verified_position,
        "LOCAL_STOP_STALE_POSITION",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", type=Path, nargs="+", required=True)
    parser.add_argument("--range", type=int, default=0, dest="seconds")
    parser.add_argument(
        "--recovery-cycles",
        type=int,
        default=0,
        help="Repeat pause/seek/play even when exact verification falls back (1–30 cycles)",
    )
    args = parser.parse_args()
    if not 0 <= args.recovery_cycles <= 30:
        parser.error("Recovery cycles must be between 0 and 30")
    if not 1 <= len(args.video) <= 4 or (len(args.video) == 1 and args.seconds != 0):
        parser.error("Use one Full clip or 2–4 comparison sources")
    # QApplication first, then load through the ordinary pinned Viewer runtime.
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    app = QApplication([])
    from pixelscope.ui.video_viewer import VideoViewer

    viewer = VideoViewer()
    viewer.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
    report = {"pass": False}
    try:
        run(
            app,
            viewer,
            [p.resolve() for p in args.video],
            report,
            args.seconds,
            args.recovery_cycles,
        )
        report["pass"] = True
    except VideoError as exc:
        report["error"] = exc.code
        report["error_detail"] = str(exc)
    finally:
        viewer.close_videos()
        end = time.monotonic() + 60
        while viewer._playback is not None and time.monotonic() < end:
            if viewer._playback.faulted:
                break
            app.processEvents()
            time.sleep(0.005)
        report["destroyed"] = viewer._playback is None
        report["pass"] = bool(report["pass"] and report["destroyed"])
        if report["destroyed"]:
            viewer.close()
        print(json.dumps(report), flush=True)
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
