"""Issue #255 scalar-only numerical and production-composed GUI diagnostics.

Use --source-root to run the same script against a baseline checkout.
The GUI probe creates/removes its own temporary PNG fixtures and settings.
"""

from __future__ import annotations

import argparse
import gc
import json
import platform
import subprocess
import sys
import tempfile
import threading
import time
import tracemalloc
from collections.abc import Callable
from contextlib import redirect_stdout
from dataclasses import asdict
from pathlib import Path


def summary(values):
    import numpy as np

    if not values:
        return {"count": 0, "p50_ms": None, "p95_ms": None, "max_ms": None}
    return {
        "count": len(values),
        "p50_ms": float(np.percentile(values, 50)),
        "p95_ms": float(np.percentile(values, 95)),
        "max_ms": float(max(values)),
    }


class SelectionTimeout(TimeoutError):
    def __init__(self, state):
        self.state = state
        super().__init__(f"selection did not settle: {state}")


def format_summary(result):
    """Render only explicitly allowed fields; never echo arbitrary diagnostic text."""
    lines = []

    def scalar(value):
        if value is None:
            return "NA"
        if isinstance(value, bool):
            return "yes" if value else "no"
        if isinstance(value, int):
            return str(value)
        if isinstance(value, float):
            return f"{value:.4f}"
        return "NA"

    def fields(data, names):
        return " ".join(f"{name}={scalar(data.get(name))}" for name in names)

    def latency(data):
        return fields(data, ("count", "p50_ms", "p95_ms", "max_ms"))

    if "numeric" in result:
        for upper, bits in (("4096", 12), ("65536", 16)):
            row = result["numeric"][upper]
            lines.append(f"numeric {bits}-bit: {latency(row)}")
            lines.append("  " + fields(row, ("tracemalloc_peak_bytes",)))
    if "gui" in result:
        gui_result = result["gui"]
        lines.append("GUI completion: " + ("PASS" if gui_result["complete"] else "FAIL"))
        lines.append(
            fields(
                gui_result,
                (
                    "pairs",
                    "source_budget_mib",
                    "preload_enabled",
                    "evicted_first_12_before_revisit",
                ),
            )
        )
        expected = (gui_result["pairs"], min(6, gui_result["pairs"]), gui_result["switches"])
        for group, target in zip(("first", "revisit", "layout"), expected, strict=True):
            rows = gui_result[group]
            status = "PASS" if len(rows) == target else ("INCOMPLETE" if rows else "NOT_RUN")
            failure = gui_result.get("failure")
            if failure and failure.get("phase") == group:
                status = "TIMEOUT"
            lines.append(f"{group}: {status} completed={len(rows)}/{target}")
            for key, label in (
                ("handler_ms", "handler"),
                ("settled_ms", "settled"),
                ("decode_worker_ms", "decode_sum"),
                ("stat_worker_ms", "stat_sum"),
            ):
                lines.append(f"  {label}: {latency(summary([row[key] for row in rows]))}")
            for key, label in (("decode_ms", "decode_call"), ("stat_ms", "stat_call")):
                samples = [value for row in rows for value in row[key]]
                lines.append(f"  {label}: {latency(summary(samples))}")
            lines.append(
                "  " + fields(gui_result["summary"][group], ("decode_calls", "stat_calls"))
            )
        cache = gui_result.get("cache")
        lines.append(
            "cache: "
            + (
                fields(cache, ("entries", "used_bytes", "hits", "misses", "evictions"))
                if cache is not None
                else "NA"
            )
        )
        failure = gui_result.get("failure")
        if failure:
            phase = failure.get("phase")
            phase = phase if phase in ("first", "revisit", "layout") else "unknown"
            lines.append(f"timeout=yes phase={phase}")
            state = failure.get("state", {})
            lines.append(
                "  "
                + fields(
                    state,
                    (
                        "expected_count",
                        "selected_match",
                        "ready_count",
                        "loading_count",
                        "pending_count",
                        "error_count",
                        "workers",
                        "pool_active",
                        "missing_without_worker",
                        "stale_drops",
                        "analysis_worker",
                        "timer",
                        "signature",
                        "panel_match",
                        "panel_count",
                        "results",
                        "decode_completed",
                        "stat_completed",
                    ),
                )
            )
        else:
            lines.append("timeout=no")
    return "\n".join(lines)


def numeric(repeats):
    import numpy as np

    from pixelscope.core.roi import RoiBounds, analyze_roi

    rng = np.random.default_rng(255)
    result = {}
    for upper in (4096, 65536):
        image = rng.integers(0, upper, (880, 1200, 3), dtype=np.uint16)
        bounds = RoiBounds(0, 0, 1200, 880)
        for _ in range(3):
            analyze_roi(image, bounds, 4096, (0.0, float(upper)))
        times = []
        for _ in range(repeats):
            start = time.perf_counter_ns()
            analyze_roi(image, bounds, 4096, (0.0, float(upper)))
            times.append((time.perf_counter_ns() - start) / 1e6)
        tracemalloc.start()
        analysis = analyze_roi(image, bounds, 4096, (0.0, float(upper)))
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        result[str(upper)] = {
            **summary(times),
            "tracemalloc_peak_bytes": peak,
            "mean": analysis.overall.mean,
            "std": analysis.overall.standard_deviation,
            "percentiles": analysis.overall.percentiles,
        }
    return result


def gui(parent, pairs, budget_mib, switches):
    import cv2
    import numpy as np
    from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QSettings, QTimer

    from pixelscope.app.bootstrap import compose_main_window_presentation, create_application
    from pixelscope.app.main_window import MainWindow
    from pixelscope.core import load_latency_trace
    from pixelscope.core.performance_settings import PerformanceSettings
    from pixelscope.io.path_discovery import ImageInput
    from pixelscope.ui import comparison_analysis_panel
    from pixelscope.workers import image_load_worker

    result = {}
    with tempfile.TemporaryDirectory(prefix="px255-fixtures-", dir=parent) as fixture_dir:
        folder = Path(fixture_dir)
        paths = []
        y, x = np.indices((880, 1200), dtype=np.uint32)
        for index in range(pairs * 2):
            image = np.stack(
                [(x * (7 + c) + y * (11 + c) + index * 271) % 65536 for c in range(3)],
                axis=-1,
            ).astype(np.uint16)
            path = folder / f"frame-{index:04}.png"
            ok, encoded = cv2.imencode(".png", image)
            if not ok:
                raise RuntimeError("fixture encoding failed")
            encoded.tofile(path)
            paths.append(path)

        with tempfile.TemporaryDirectory(prefix="px255-settings-") as settings_dir:
            app = create_application(["issue255"])
            QSettings.setDefaultFormat(QSettings.Format.IniFormat)
            QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, settings_dir)

            analysis_calls = []
            decode_calls = []
            original_analyze = comparison_analysis_panel.analyze_roi
            original_read = image_load_worker.read_image
            original_timer = load_latency_trace.PhaseTimer
            gui_thread = threading.get_ident()
            phases = []

            class DiagnosticPhaseTimer:
                def __init__(self, group, *, document_id=None):
                    self.group = group
                    self.previous = time.perf_counter_ns()

                def checkpoint(self, stage):
                    now = time.perf_counter_ns()
                    if threading.get_ident() == gui_thread:
                        phases.append((f"{self.group}.{stage}", (now - self.previous) / 1e6))
                    self.previous = now

            def timed(fn: Callable, records: list):
                def wrapper(*args, **kwargs):
                    start = time.perf_counter_ns()
                    try:
                        return fn(*args, **kwargs)
                    finally:
                        records.append((time.perf_counter_ns() - start) / 1e6)

                return wrapper

            comparison_analysis_panel.analyze_roi = timed(original_analyze, analysis_calls)
            image_load_worker.read_image = timed(original_read, decode_calls)
            load_latency_trace.PhaseTimer = DiagnosticPhaseTimer
            window = MainWindow(
                performance_settings=PerformanceSettings(
                    source_residency_bytes=budget_mib * 1024**2, preload_enabled=False
                )
            )
            try:
                compose_main_window_presentation(window)
                window.resize(1200, 800)
                window.show()
                panel = window.comparison_analysis_panel
                panel.histogram_bins.setCurrentText("4096")
                ids = window._register_inputs(
                    tuple(ImageInput(path) for path in paths), resolve_raw_profiles=False
                )
                assert len(ids) == len(paths)

                def wait_idle(expected, a, d):
                    deadline = time.monotonic() + 30
                    while True:
                        if (
                            not window._workers
                            and all(window.documents[key].source is not None for key in expected)
                            and panel._worker is None
                            and not panel._refresh_timer.isActive()
                            and panel._completed_signature == panel._request_signature
                            and {d.document_id for d in panel._documents} == set(expected)
                            and len(panel.last_results) == len(expected)
                        ):
                            return
                        if time.monotonic() >= deadline:
                            state = {
                                "workers": len(window._workers),
                                "loads": [window.documents[k].loading_state for k in expected],
                                "selected": [
                                    d.document_id in expected for d in window.selected_documents
                                ],
                                "analysis_worker": panel._worker is not None,
                                "timer": panel._refresh_timer.isActive(),
                                "signature": panel._completed_signature == panel._request_signature,
                                "panel_count": len(panel._documents),
                                "results": len(panel.last_results),
                            }
                            targets = set(window._load_worker_targets.values())
                            documents = [window.documents[k] for k in expected]
                            state.update(
                                {
                                    "expected_count": len(expected),
                                    "selected_match": {
                                        doc.document_id for doc in window.selected_documents
                                    }
                                    == set(expected),
                                    "ready_count": sum(doc.source is not None for doc in documents),
                                    "loading_count": state["loads"].count("loading"),
                                    "pending_count": state["loads"].count("pending"),
                                    "error_count": state["loads"].count("error"),
                                    "pool_active": window._load_pool.activeThreadCount(),
                                    "missing_without_worker": sum(
                                        doc.source is None and doc.document_id not in targets
                                        for doc in documents
                                    ),
                                    "stale_drops": (
                                        window.runtime_diagnostics_snapshot().normal_load_stale_drop_count
                                    ),
                                    "panel_match": {doc.document_id for doc in panel._documents}
                                    == set(expected),
                                    "decode_completed": len(decode_calls) - d,
                                    "stat_completed": len(analysis_calls) - a,
                                }
                            )
                            raise SelectionTimeout(state)
                        # Let queued worker results and DeferredDelete events run in
                        # a Qt event loop instead of manually pumping processEvents.
                        # Keep the same deadline and settle predicate.
                        loop = QEventLoop()
                        QTimer.singleShot(5, loop.quit)
                        loop.exec()

                def measure(action, expected):
                    a, d = len(analysis_calls), len(decode_calls)
                    phases.clear()
                    start = time.perf_counter_ns()
                    action()
                    returned = time.perf_counter_ns()
                    wait_idle(expected, a, d)
                    phase_ms = {}
                    for stage, elapsed in phases:
                        phase_ms[stage] = phase_ms.get(stage, 0.0) + elapsed
                    return {
                        "gui_phase_ms": phase_ms,
                        "handler_ms": (returned - start) / 1e6,
                        "settled_ms": (time.perf_counter_ns() - start) / 1e6,
                        "decode_calls": len(decode_calls) - d,
                        "decode_worker_ms": sum(decode_calls[d:]),
                        "decode_ms": decode_calls[d:],
                        "stat_calls": len(analysis_calls) - a,
                        "stat_worker_ms": sum(analysis_calls[a:]),
                        "stat_ms": analysis_calls[a:],
                    }

                def pair(index):
                    selected = ids[index * 2 : index * 2 + 2]
                    print(f"pair {index + 1}/{pairs}", file=sys.stderr, flush=True)
                    return measure(lambda: window._select_document_ids(selected), selected)

                first, revisit, layout = [], [], []
                evicted_before_return = None
                failure = None
                phase = "first"
                try:
                    for index in range(pairs):
                        first.append(pair(index))
                    evicted_before_return = sum(
                        window.documents[key].source is None for key in ids[:12]
                    )
                    phase = "revisit"
                    for index in range(min(6, pairs)):
                        revisit.append(pair(index))
                    phase = "layout"
                    current = ids[(min(6, pairs) - 1) * 2 : min(6, pairs) * 2]
                    for index in range(switches):
                        mode = "Single View" if index % 2 == 0 else "Multi View"
                        layout.append(measure(lambda m=mode: window.set_layout_mode(m), current))
                except SelectionTimeout as exc:
                    failure = {"phase": phase, "message": str(exc), "state": exc.state}

                result = {
                    "complete": failure is None,
                    "failure": failure,
                    "pairs": pairs,
                    "switches": switches,
                    "source_budget_mib": budget_mib,
                    "preload_enabled": False,
                    "evicted_first_12_before_revisit": evicted_before_return,
                    "first": first,
                    "revisit": revisit,
                    "layout": layout,
                    "summary": {
                        group: {
                            "handler": summary([row["handler_ms"] for row in rows]),
                            "settled": summary([row["settled_ms"] for row in rows]),
                            "decode_calls": sum(row["decode_calls"] for row in rows),
                            "stat_calls": sum(row["stat_calls"] for row in rows),
                        }
                        for group, rows in (
                            ("first", first),
                            ("revisit", revisit),
                            ("layout", layout),
                        )
                    },
                    "cache": (
                        asdict(panel.roi_result_cache.diagnostics)
                        if hasattr(panel, "roi_result_cache")
                        else None
                    ),
                }
            finally:
                window.close()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                app.processEvents()
                comparison_analysis_panel.analyze_roi = original_analyze
                image_load_worker.read_image = original_read
                load_latency_trace.PhaseTimer = original_timer
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--mode", choices=("numeric", "gui", "both"), default="numeric")
    parser.add_argument("--fixture-parent", type=Path, default=None)
    parser.add_argument("--pairs", type=int, default=44)
    parser.add_argument("--budget-mib", type=int, default=256)
    parser.add_argument("--switches", type=int, default=10)
    parser.add_argument("--repeats", type=int, default=15)
    parser.add_argument(
        "--summary",
        action="store_true",
        help="Print allowlisted scalar results instead of JSON (stdout only).",
    )
    args = parser.parse_args()
    if min(args.pairs, args.budget_mib, args.switches, args.repeats) <= 0:
        parser.error("counts and budget must be positive")
    root = args.source_root.resolve()
    sys.path.insert(0, str(root / "src"))
    import cv2
    import numpy as np

    from pixelscope.core import roi

    assert Path(roi.__file__).resolve().is_relative_to(root / "src")
    assert gc.isenabled()
    result = {
        "revision": subprocess.check_output(
            ["git", "-C", str(root), "rev-parse", "HEAD"], text=True
        ).strip(),
        "dirty_tracked": bool(
            subprocess.check_output(
                ["git", "-C", str(root), "diff", "HEAD", "--stat"], text=True
            ).strip()
        ),
        "python": platform.python_version(),
        "platform": platform.system(),
        "numpy": np.__version__,
        "opencv": cv2.__version__,
        "automatic_gc": gc.isenabled(),
    }

    def run():
        if args.mode in ("numeric", "both"):
            result["numeric"] = numeric(args.repeats)
        if args.mode in ("gui", "both"):
            result["gui"] = gui(args.fixture_parent, args.pairs, args.budget_mib, args.switches)

    if args.summary:
        # Keep incidental application logging separate from shareable stdout.
        with redirect_stdout(sys.stderr):
            run()
        print(format_summary(result))
    else:
        run()
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
