"""Scalar-only probe of two already painted images in the production workspace.

Creates synthetic PNGs in a disposable subdirectory, never reads user images.
Use --source-root to compare against an earlier checkout with the same harness.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from time import perf_counter

if __package__:
    from scripts.issue255_benchmark import summary
else:
    from issue255_benchmark import summary


def run(args):
    import cv2
    import numpy as np
    from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QSettings, QTimer

    from pixelscope.app.bootstrap import compose_main_window_presentation, create_application
    from pixelscope.app.main_window import MainWindow
    from pixelscope.core.performance_settings import PerformanceSettings
    from pixelscope.core.roi import RoiBounds
    from pixelscope.io.path_discovery import ImageInput
    from pixelscope.ui import comparison_analysis_panel as analysis
    from pixelscope.workers import image_load_worker

    if not Path(analysis.__file__).resolve().is_relative_to(args.source_root.resolve() / "src"):
        raise RuntimeError("incorrect source root")
    app = create_application(["issue257"])
    shape = {"small": (512, 512), "fhd": (1080, 1920), "uhd": (2160, 3840)}[args.size]

    def run_bits(bits):
        with (
            tempfile.TemporaryDirectory(prefix="px257-", dir=args.fixture_parent) as fixture,
            tempfile.TemporaryDirectory(prefix="px257-settings-") as settings,
        ):
            QSettings.setDefaultFormat(QSettings.Format.IniFormat)
            QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, settings)
            QSettings().clear()
            paths = []
            rng = np.random.default_rng(257)
            for index in range(2):
                image = rng.integers(0, 1 << bits, (*shape, 3), dtype=np.uint16)
                ok, encoded = cv2.imencode(".png", image)
                if not ok:
                    raise RuntimeError("fixture encoding failed")
                path = Path(fixture) / f"synthetic-{index}.png"
                encoded.tofile(path)
                paths.append(path)
                del image, encoded

            read, compute = image_load_worker.read_image, analysis.analyze_roi
            decode_times, stat_times = [], []

            def timed(fn, values):
                def call(*a, **kw):
                    start = perf_counter()
                    try:
                        return fn(*a, **kw)
                    finally:
                        values.append((perf_counter() - start) * 1000)

                return call

            image_load_worker.read_image = timed(read, decode_times)
            analysis.analyze_roi = timed(compute, stat_times)
            window = MainWindow(
                performance_settings=PerformanceSettings(
                    source_residency_bytes=1024**3, preload_enabled=False
                )
            )
            group = {"bits": bits, "phases": {}, "cache": None, "timeout": False}
            try:
                compose_main_window_presentation(window)
                window.resize(1500, 900)
                window.show()
                panel = window.comparison_analysis_panel
                painted = set()
                for viewer in window.multi_compare_view.viewers:
                    viewer.first_frame_painted.connect(painted.add)
                ids = window._register_inputs(
                    tuple(ImageInput(path) for path in paths), resolve_raw_profiles=False
                )

                def wait_ready():
                    deadline = perf_counter() + args.timeout
                    while True:
                        token = panel.get_current_analysis_token()
                        if (
                            not window._workers
                            and set(ids) <= painted
                            and panel._worker is None
                            and token is not None
                            and token == panel.get_presented_analysis_token()
                            and len(panel.last_results) == 2
                        ):
                            return
                        if perf_counter() >= deadline:
                            raise TimeoutError
                        loop = QEventLoop()
                        QTimer.singleShot(1, loop.quit)
                        loop.exec()

                def phase(name, actions):
                    handlers, settled, gaps = [], [], []
                    d, s = len(decode_times), len(stat_times)
                    row = {
                        "expected": len(actions),
                        "handler": handlers,
                        "settled": settled,
                        "event_gap": gaps,
                        "decode": [],
                        "stat": [],
                    }
                    group["phases"][name] = row
                    last = perf_counter()

                    def tick():
                        nonlocal last
                        now = perf_counter()
                        gaps.append((now - last) * 1000)
                        last = now

                    timer = QTimer()
                    timer.setInterval(5)
                    timer.timeout.connect(tick)
                    timer.start()
                    try:
                        for action in actions:
                            start = perf_counter()
                            action()
                            handlers.append((perf_counter() - start) * 1000)
                            wait_ready()
                            # Process a posted event even when no analysis was needed.
                            loop = QEventLoop()
                            QTimer.singleShot(0, loop.quit)
                            loop.exec()
                            settled.append((perf_counter() - start) * 1000)
                    finally:
                        timer.stop()
                        row["decode"] = decode_times[d:]
                        row["stat"] = stat_times[s:]

                phase("first", [lambda: window._select_document_ids(ids)])
                assert window.central_stack.currentWidget() is window.multi_compare_view
                arrays = tuple(window.documents[key].source for key in ids)
                rois = [RoiBounds(10 + i * 3, 10 + i * 3, 200, 200) for i in range(args.repeats)]
                phase("cold_roi", [lambda roi=roi: window._shared_roi_changed(roi) for roi in rois])
                phase(
                    "warm_roi",
                    [lambda roi=roi: window._shared_roi_changed(roi) for roi in rois],
                )
                phase(
                    "layout",
                    [
                        lambda mode=mode: window.set_layout_mode(mode)
                        for mode in ("Single View", "Multi View") * args.repeats
                    ],
                )
                assert all(
                    window.documents[key].source is array
                    for key, array in zip(ids, arrays, strict=True)
                )
            except TimeoutError:
                group["timeout"] = True
            finally:
                if hasattr(window.comparison_analysis_panel, "roi_result_cache"):
                    group["cache"] = window.comparison_analysis_panel.roi_result_cache.diagnostics
                window.close()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                app.processEvents()
                image_load_worker.read_image = read
                analysis.analyze_roi = compute
        return group

    return [run_bits(bits) for bits in (12, 16)]


def format_summary(results):
    lines = []
    for group in results:
        lines.append(
            f'{int(group["bits"])}-bit content in uint16 PNG; timeout={int(group["timeout"])}'
        )
        for phase in ("first", "cold_roi", "warm_roi", "layout"):
            row = group["phases"].get(phase)
            if row is None:
                lines.append(f"  {phase}: NOT_RUN")
                continue
            status = "PASS" if len(row["settled"]) == row["expected"] else "TIMEOUT"
            lines.append(f'  {phase}: {status} completed={len(row["settled"])}/{row["expected"]}')
            for metric in ("handler", "settled", "event_gap", "decode", "stat"):
                values = summary(row[metric])
                fields = " ".join(
                    f"{key}={value:.3f}" if isinstance(value, float) else f"{key}={value}"
                    for key, value in values.items()
                )
                lines.append(f"    {metric}: {fields}")
        cache = group["cache"]
        if cache is not None:
            lines.append(
                "  cache: "
                + " ".join(
                    f"{key}={int(getattr(cache, key))}"
                    for key in ("entries", "used_bytes", "hits", "misses", "evictions")
                )
            )
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--fixture-parent", type=Path)
    parser.add_argument("--size", choices=("small", "fhd", "uhd"), default="fhd")
    parser.add_argument("--repeats", type=int, choices=range(2, 21), default=8)
    parser.add_argument("--timeout", type=int, default=60)
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("timeout must be positive")
    sys.path.insert(0, str(args.source_root.resolve() / "src"))
    try:
        with redirect_stdout(sys.stderr):
            results = run(args)
    except Exception:
        # No exception text/path on the shareable summary stream.
        print("status=ERROR")
        return 1
    print(format_summary(results))
    return int(any(group["timeout"] for group in results))


if __name__ == "__main__":
    raise SystemExit(main())
