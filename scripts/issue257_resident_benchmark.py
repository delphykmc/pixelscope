"""Scalar-only probe of already painted images in the production workspace.

Creates synthetic PNGs in a disposable subdirectory, never reads user images.
Use --source-root to compare against an earlier checkout with the same harness.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from contextlib import redirect_stdout
from math import ceil
from pathlib import Path
from time import perf_counter

if __package__:
    from scripts.issue255_benchmark import summary
else:
    from issue255_benchmark import summary


def run(args):
    import cv2
    import numpy as np
    from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QPointF, QSettings, Qt, QTimer
    from PySide6.QtGui import QMouseEvent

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
    image_count = getattr(args, "images", 2)
    show_pivot = getattr(args, "pivot", False)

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
            for index in range(image_count):
                image = rng.integers(
                    0, 1 << bits, (*shape, 3), dtype=np.uint8 if bits == 8 else np.uint16
                )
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
            group = {
                "bits": bits,
                "images": image_count,
                "pivot": show_pivot,
                "phases": {},
                "cache": None,
                "timeout": False,
            }
            stage_times = {
                "stats_transaction": [],
                "histogram_render": [],
                "pivot_render": [],
            }
            stage_methods = {
                "stats_transaction": "_render",
                "histogram_render": "_render_histogram",
                "pivot_render": "_render_pivot",
            }
            panel_type = analysis.ComparisonAnalysisPanel
            originals = {key: getattr(panel_type, method) for key, method in stage_methods.items()}
            for key, method in stage_methods.items():
                setattr(panel_type, method, timed(originals[key], stage_times[key]))

            def stage_offsets():
                return {key: len(times) for key, times in stage_times.items()}

            def collect_stages(row, offsets):
                for key, times in stage_times.items():
                    row[key] = times[offsets[key] :]

            try:
                compose_main_window_presentation(window)
                window.resize(1500, 900)
                window.show()
                panel = window.comparison_analysis_panel
                panel.histogram_bins.setCurrentText(args.bins)
                if show_pivot:
                    panel.statistics_view.setCurrentText("Pivot")
                if args.hover:
                    window.bottom_dock.show()
                    window.bottom_tabs.setCurrentIndex(0)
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
                            and len(panel.last_results) == image_count
                            and panel.get_presented_histogram_token() is not None
                            and panel.get_current_histogram_token()
                            == panel.get_presented_histogram_token()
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
                    offsets = stage_offsets()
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
                        collect_stages(row, offsets)

                def roi_step(viewer):
                    # Distinct source offsets must also remain distinct after
                    # mapping to integer viewport pixels (especially 6 UHD).
                    a = viewer._graphics.mapFromScene(
                        viewer.view_box.mapViewToScene(QPointF(0, 0))
                    )
                    b = viewer._graphics.mapFromScene(
                        viewer.view_box.mapViewToScene(QPointF(200, 0))
                    )
                    return max(8, ceil(400 / max(1, abs(b.x() - a.x()))))

                def burst():
                    # Distinct ROIs, actual viewport events, absolute scheduled
                    # deadlines. Never wait for Stat between mouse gestures.
                    viewer = window.multi_compare_view.visible_viewers[0]
                    window.fit_image()
                    loop = QEventLoop()
                    QTimer.singleShot(20, loop.quit)
                    loop.exec()
                    viewport = viewer._graphics.viewport()
                    left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
                    ctrl = Qt.KeyboardModifier.ControlModifier
                    d, s = len(decode_times), len(stat_times)
                    offsets = stage_offsets()
                    row = {
                        "expected": args.repeats,
                        "committed": 0,
                        "handler": [],
                        "settled": [],
                        "input_late": [],
                        "decode": [],
                        "stat": [],
                    }
                    group["phases"]["burst_roi"] = row
                    commits = []
                    callback = commits.append
                    viewer.roi_changed.connect(callback)
                    previous = window._shared_roi
                    began = perf_counter()
                    actions = []
                    step = roi_step(viewer)
                    for i in range(args.repeats):
                        offset = 260 + i * step
                        a = viewer._graphics.mapFromScene(
                            viewer.view_box.mapViewToScene(QPointF(offset, 50))
                        )
                        b = viewer._graphics.mapFromScene(
                            viewer.view_box.mapViewToScene(QPointF(offset - 200, 250))
                        )
                        if not viewport.rect().contains(a) or not viewport.rect().contains(b):
                            raise RuntimeError("burst fixture outside viewport")
                        for fraction, kind, point, button, buttons in (
                            (0, QEvent.Type.MouseButtonPress, a, left, left),
                            (0.25, QEvent.Type.MouseMove, b, none, left),
                            (0.5, QEvent.Type.MouseButtonRelease, b, left, none),
                        ):
                            actions.append(
                                (
                                    (i + fraction) * args.burst_interval_ms,
                                    kind,
                                    point,
                                    button,
                                    buttons,
                                )
                            )
                    try:
                        for due, kind, point, button, buttons in actions:
                            # Wait to the original deadline, not a new delay
                            # based on previous callback completion.
                            remaining = due - (perf_counter() - began) * 1000
                            while remaining > 0:
                                loop = QEventLoop()
                                QTimer.singleShot(int(remaining) + 1, loop.quit)
                                loop.exec()
                                remaining = due - (perf_counter() - began) * 1000
                            start = perf_counter()
                            row["input_late"].append(max(0.0, (start - began) * 1000 - due))
                            event = QMouseEvent(
                                kind,
                                QPointF(point),
                                QPointF(viewport.mapToGlobal(point)),
                                button,
                                buttons,
                                ctrl,
                            )
                            app.sendEvent(viewport, event)
                            row["handler"].append((perf_counter() - start) * 1000)
                            if kind == QEvent.Type.MouseButtonRelease:
                                current = window._shared_roi
                                if current is not None and current != previous:
                                    row["committed"] += 1
                                previous = current
                        final_release = perf_counter()
                        wait_ready()
                        row["settled"].append((perf_counter() - final_release) * 1000)
                        row["distinct"] = len(set(commits))
                    finally:
                        viewer.roi_changed.disconnect(callback)
                        row["decode"] = decode_times[d:]
                        row["stat"] = stat_times[s:]
                        collect_stages(row, offsets)

                def hover():
                    # Commit actual Ctrl gestures, then move the cursor at absolute
                    # 5 ms deadlines for 350 ms. Do not wait for analysis between
                    # release and hover. Report both delivery and guide callbacks.
                    viewer = window.multi_compare_view.visible_viewers[0]
                    viewport = viewer._graphics.viewport()
                    window.fit_image()
                    loop = QEventLoop()
                    QTimer.singleShot(20, loop.quit)
                    loop.exec()
                    left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
                    ctrl = Qt.KeyboardModifier.ControlModifier
                    no_modifiers = Qt.KeyboardModifier.NoModifier
                    row = {
                        "expected": args.repeats,
                        "committed": 0,
                        "distinct": 0,
                        "handler": [],
                        "settled": [],
                        "input_late": [],
                        "guide_gap": [],
                        "guide_count": 0,
                        "decode": [],
                        "stat": [],
                    }
                    group["phases"]["hover_roi"] = row
                    d, s = len(decode_times), len(stat_times)
                    offsets = stage_offsets()
                    commits = set()
                    last_guide = None
                    settled_at = None

                    def completed():
                        nonlocal settled_at
                        if settled_at is None:
                            settled_at = perf_counter()

                    def cursor(*_args):
                        nonlocal last_guide
                        now = perf_counter()
                        row["guide_count"] += 1
                        if last_guide is not None:
                            row["guide_gap"].append((now - last_guide) * 1000)
                        last_guide = now

                    def position(x, y):
                        point = viewer._graphics.mapFromScene(
                            viewer.view_box.mapViewToScene(QPointF(x, y))
                        )
                        if not viewport.rect().contains(point):
                            raise RuntimeError("hover fixture outside viewport")
                        return point

                    def send(kind, point, button, buttons, modifiers):
                        app.sendEvent(
                            viewport,
                            QMouseEvent(
                                kind,
                                QPointF(point),
                                QPointF(viewport.mapToGlobal(point)),
                                button,
                                buttons,
                                modifiers,
                            ),
                        )

                    viewer.cursor_moved.connect(cursor)
                    panel.analysis_settled.connect(completed)
                    panel.cached_analysis_presented.connect(completed)
                    try:
                        step = roi_step(viewer)
                        for i in range(args.repeats):
                            start = position(270 + i * step, 55)
                            end = position(70 + i * step, 255)
                            previous = window._shared_roi
                            send(QEvent.Type.MouseButtonPress, start, left, left, ctrl)
                            send(QEvent.Type.MouseMove, end, none, left, ctrl)
                            settled_at = None
                            release = perf_counter()
                            send(QEvent.Type.MouseButtonRelease, end, left, none, ctrl)
                            current = window._shared_roi
                            if current is not None and current != previous:
                                row["committed"] += 1
                                commits.add(current)
                            last_guide = release
                            for j in range(70):
                                due = release + j * 0.005
                                remaining = (due - perf_counter()) * 1000
                                while remaining > 0:
                                    loop = QEventLoop()
                                    QTimer.singleShot(int(remaining) + 1, loop.quit)
                                    loop.exec()
                                    remaining = (due - perf_counter()) * 1000
                                start_time = perf_counter()
                                row["input_late"].append(max(0.0, (start_time - due) * 1000))
                                send(
                                    QEvent.Type.MouseMove,
                                    position(100 + j * 3, 150 + j % 50 * 2),
                                    none,
                                    none,
                                    no_modifiers,
                                )
                                row["handler"].append((perf_counter() - start_time) * 1000)
                            wait_ready()
                            if settled_at is None:
                                raise RuntimeError("missing settled signal")
                            row["settled"].append((settled_at - release) * 1000)
                        row["distinct"] = len(commits)
                    finally:
                        viewer.cursor_moved.disconnect(cursor)
                        panel.analysis_settled.disconnect(completed)
                        panel.cached_analysis_presented.disconnect(completed)
                        row["decode"] = decode_times[d:]
                        row["stat"] = stat_times[s:]
                        collect_stages(row, offsets)

                phase("first", [lambda: window._select_document_ids(ids)])
                assert window.central_stack.currentWidget() is window.multi_compare_view
                arrays = tuple(window.documents[key].source for key in ids)
                burst()
                if args.hover:
                    hover()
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
                for key, method in stage_methods.items():
                    setattr(panel_type, method, originals[key])
                image_load_worker.read_image = read
                analysis.analyze_roi = compute
        return group

    return [run_bits(bits) for bits in ((8, 12, 16) if args.include_8bit else (12, 16))]


def format_summary(results):
    lines = []
    for group in results:
        storage = "uint8" if group["bits"] == 8 else "uint16"
        lines.append(
            f'{int(group["bits"])}-bit content in {storage} PNG; timeout={int(group["timeout"])}'
        )
        if "images" in group:
            lines.append(f'  images={int(group["images"])} pivot={int(group["pivot"])}')
        for phase in ("first", "burst_roi", "hover_roi", "cold_roi", "warm_roi", "layout"):
            row = group["phases"].get(phase)
            if row is None:
                lines.append(f"  {phase}: NOT_RUN")
                continue
            if phase in ("burst_roi", "hover_roi"):
                status = (
                    "PASS"
                    if row["committed"] == row["expected"] == row.get("distinct", 0)
                    and row["settled"]
                    and (
                        phase != "hover_roi"
                        or (len(row["settled"]) == row["expected"] and row["guide_count"] > 0)
                    )
                    else "INCOMPLETE"
                )
                lines.append(
                    f'  {phase}: {status} committed={row["committed"]}/{row["expected"]} '
                    f'distinct={row.get("distinct", 0)}'
                )
            else:
                status = "PASS" if len(row["settled"]) == row["expected"] else "TIMEOUT"
                lines.append(
                    f'  {phase}: {status} completed={len(row["settled"])}/{row["expected"]}'
                )
            if phase == "hover_roi":
                lines.append(f'    guide_count={int(row["guide_count"])}')
            for metric in (
                "handler",
                "settled",
                "event_gap",
                "input_late",
                "guide_gap",
                "decode",
                "stat",
                "stats_transaction",
                "histogram_render",
                "pivot_render",
            ):
                if metric not in row:
                    continue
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
    parser.add_argument("--hover", action="store_true", help="Exercise cursor moves after Ctrl ROI")
    parser.add_argument("--include-8bit", action="store_true")
    parser.add_argument("--images", type=int, choices=(2, 4, 6), default=2)
    parser.add_argument("--pivot", action="store_true", help="Measure visible Pivot updates")
    parser.add_argument("--bins", choices=("Auto", "256", "1024", "4096"), default="Auto")
    parser.add_argument("--burst-interval-ms", type=int, default=40)
    args = parser.parse_args()
    if args.timeout <= 0 or args.burst_interval_ms <= 0:
        parser.error("timeout and burst interval must be positive")
    sys.path.insert(0, str(args.source_root.resolve() / "src"))
    try:
        with redirect_stdout(sys.stderr):
            results = run(args)
    except Exception:
        # No exception text/path on the shareable summary stream.
        print("status=ERROR")
        return 1
    print(format_summary(results))
    return int(
        any(
            group["timeout"]
            or group["phases"]["burst_roi"]["committed"] != args.repeats
            or group["phases"]["burst_roi"].get("distinct", 0) != args.repeats
            or (
                args.hover
                and (
                    group["phases"].get("hover_roi", {}).get("committed") != args.repeats
                    or group["phases"]["hover_roi"].get("distinct") != args.repeats
                    or len(group["phases"]["hover_roi"]["settled"]) != args.repeats
                    or group["phases"]["hover_roi"]["guide_count"] == 0
                )
            )
            for group in results
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
