"""Observational synthetic playback probe; emits scalar metrics, never paths/pixels."""

from __future__ import annotations

import argparse
import json
import platform
import tempfile
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from pixelscope.ui.video_playback_panel import VideoPlaybackPanel
from scripts.video_v01_fixtures import truth_rgb


class _ProbePanel(VideoPlaybackPanel):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[tuple[int, float, float]] = []

    def _publish(self, presentation):  # noqa: ANN001
        start = perf_counter()
        super()._publish(presentation)
        self.records.append((presentation.reference_index, start, perf_counter() - start))


def _wait(predicate, timeout_ms=30000):  # noqa: ANN001
    loop = QEventLoop()
    timer = QTimer()
    timer.setInterval(5)
    timer.timeout.connect(lambda: loop.quit() if predicate() else None)
    timer.start()
    QTimer.singleShot(timeout_ms, loop.quit)
    if not predicate():
        loop.exec()
    timer.stop()
    if not predicate():
        raise TimeoutError("Probe did not settle")


def _write_benchmark(path: Path, width: int, height: int, count: int, fps: int) -> None:
    writer = cv2.VideoWriter(
        str(path), cv2.CAP_FFMPEG, cv2.VideoWriter_fourcc(*"mp4v"), fps, (width, height)
    )
    try:
        if not writer.isOpened():
            raise RuntimeError("Synthetic MP4 writer unavailable")
        for index in range(count):
            writer.write(cv2.cvtColor(truth_rgb(index, width, height), cv2.COLOR_RGB2BGR))
    finally:
        writer.release()


def _measure(paths: tuple[Path, ...], frames: int) -> dict:
    panel = _ProbePanel()
    panel.resize(1400, 800)
    panel.show()
    start = perf_counter()
    try:
        panel.open_paths(paths)
        _wait(lambda: panel.presentation is not None)
        first_ms = (perf_counter() - start) * 1000
        if len(paths) == 2:
            panel.confirm.setChecked(True)
        panel.records.clear()
        start = perf_counter()
        panel.toggle_play()
        _wait(
            lambda: bool(panel.records)
            and (panel.records[-1][0] >= frames - 2 or not panel._playing)
        )
        elapsed = perf_counter() - start
        records = list(panel.records)
        if not records:
            raise RuntimeError("No playback frames published")
        if panel._playing:
            panel.toggle_play()
        _wait(lambda: not panel.controller.busy)
        seek = []
        for index in (0, frames // 2, 1, frames - 2):
            t = perf_counter()
            panel.seek(index)
            _wait(lambda: not panel.controller.busy)
            if panel.presentation is None or panel.presentation.reference_index != index:
                raise RuntimeError("Exact seek did not settle")
            seek.append((perf_counter() - t) * 1000)
        return {
            "first_frame_ms": round(first_ms, 2),
            "published_frames": len(records),
            "skipped_ordinals": max(0, records[-1][0] - len(records)),
            "publication_gap_p95_ms": round(
                float(
                    np.percentile(
                        [(b[1] - a[1]) * 1000 for a, b in zip(records, records[1:], strict=False)],
                        95,
                    )
                ),
                2,
            )
            if len(records) > 1
            else None,
            "last_published_index": records[-1][0] if records else None,
            "play_elapsed_s": round(elapsed, 3),
            "published_fps": round(len(records) / elapsed, 2),
            "publish_handler_p95_ms": round(
                float(np.percentile([r[2] * 1000 for r in records], 95)), 2
            ),
            "seek_p50_ms": round(float(np.percentile(seek, 50)), 2),
            "seek_p95_ms": round(float(np.percentile(seek, 95)), 2),
        }
    finally:
        panel.shutdown()
        _wait(lambda: panel.controller.closed)
        panel.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frames", type=int, default=48)
    parser.add_argument("--fps", type=int, choices=(24, 30, 60), default=30)
    parser.add_argument("--work-dir", type=Path)
    args = parser.parse_args()
    if not 12 <= args.frames <= 240:
        parser.error("frames must be between 12 and 240")
    app = QApplication.instance() or QApplication([])
    results = {
        "python": platform.python_version(),
        "opencv": cv2.__version__,
        "nominal_fps": args.fps,
        "frames": args.frames,
        "scenes": {},
    }
    with tempfile.TemporaryDirectory(prefix="video-v02-probe-", dir=args.work_dir) as directory:
        for label, width, height in (("fhd", 1920, 1080), ("uhd", 3840, 2160)):
            a, b = Path(directory) / f"{label}-a.mp4", Path(directory) / f"{label}-b.mp4"
            _write_benchmark(a, width, height, args.frames, args.fps)
            _write_benchmark(b, width, height, args.frames, args.fps)
            for paths in ((a,), (a, b)):
                results["scenes"][f"{label}_{len(paths)}"] = _measure(paths, args.frames)
    print(json.dumps(results, indent=2))
    del app
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
