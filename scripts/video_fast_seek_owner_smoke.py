"""Owner-only real Qt + pinned D3D11 DLL fast-seek smoke; use a long eligible MP4."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from pixelscope.video import State, VideoError


def require(condition, code):
    if not condition:
        raise VideoError(code)


def run(app, viewer, video, report):
    def wait(predicate, timeout=60):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            app.processEvents()
            if viewer._error is not None:
                raise VideoError("VIEWER_NATIVE_ERROR", viewer._error)
            playback = viewer._playback
            if playback and playback.interactive and predicate(playback.snapshot):
                return playback.snapshot
            time.sleep(0.002)
        raise VideoError("FAST_SEEK_SMOKE_TIMEOUT")

    viewer.fast_seek.setChecked(True)
    viewer.show()
    start = time.monotonic()
    viewer.open_paths((str(video),), 0)
    seed = wait(lambda s: s.state == State.PAUSED and s.position == 0)
    require(seed.provisional_position is None, "FAST_SEEK_SEED_NOT_VERIFIED")
    require(seed.expected_sets is not None and seed.expected_sets >= 120, "CLIP_TOO_SHORT")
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

    far, latency = seek_to(target, lambda: viewer.timeline.setValue(target))
    report["seek_ms"] = latency
    report["seek_indexed"] = far.indexed_sets
    report["seek_verified_position"] = far.position
    report["seek_provisional_position"] = far.provisional_position
    # An ordinary verified fallback is safe, but is not proof of GPU fast seek.
    require(far.provisional_position == target, "FAST_SEEK_NO_PROVISIONAL_PRESENT")
    require(far.position == seed.position, "FAST_SEEK_VERIFIED_POSITION_CHANGED")
    prior, latency = seek_to(target - 1, viewer.previous_button.click)
    report["previous_ms"] = latency
    report["previous_provisional"] = prior.provisional_position is not None
    after, latency = seek_to(target, viewer.next_button.click)
    report["next_ms"] = latency

    report["before_play_indexed"] = after.indexed_sets
    report["before_play_provisional"] = after.provisional_position is not None
    start = time.monotonic()
    viewer.play_button.click()
    playing = wait(
        lambda s: s.state in (State.PLAYING, State.ENDED)
        and s.provisional_position is None
        and s.position is not None
        and s.position >= target
        and s.play_presented > after.play_presented
    )
    report["first_verified_play_ms"] = (time.monotonic() - start) * 1000
    report["play_presented"] = playing.play_presented
    report["play_dropped"] = playing.play_dropped
    require(playing.position < playing.indexed_sets, "FAST_SEEK_PLAY_NOT_VERIFIED")
    viewer.stop_button.click()
    stopped = wait(lambda s: s.state == State.READY and s.position is None)
    require(stopped.provisional_position is None, "FAST_SEEK_STOP_STALE_PREVIEW")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", type=Path, required=True)
    args = parser.parse_args()
    # QApplication first, then load through the ordinary pinned Viewer runtime.
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    app = QApplication([])
    from pixelscope.ui.video_viewer import VideoViewer

    viewer = VideoViewer()
    viewer.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
    report = {"pass": False}
    try:
        run(app, viewer, args.video.resolve(), report)
        report["pass"] = True
    except VideoError as exc:
        report["error"] = exc.code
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
