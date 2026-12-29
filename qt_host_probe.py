"""Independent Qt host for the native video DLL; no Pixelscope application imports."""
import argparse
import ctypes as c
import json
import math
import os
import sys
import time
from pathlib import Path

from bridge_ctypes_smoke import PTR, U32, U64, Completion, Open, Status, abi
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QMainWindow,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

OPEN, PLAY, CLOSE = 1, 2, 6
CLOSED, READY, ENDED, FAULTED, OPENING, STOPPED = 0, 1, 5, 6, 7, 10
OK, CANCELLED = 0, 4
POLL_MS = 15
MAX_HEARTBEATS = 100_000


def check(condition, code):
    if not condition:
        raise RuntimeError(code)


def ms(start):
    return (time.perf_counter() - start) * 1000


def summary(values):
    if not values:
        return {"count": 0, "p95_ms": None, "max_ms": None}
    ordered = sorted(values)
    return {
        "count": len(values),
        "p95_ms": round(ordered[math.ceil(len(values) * 0.95) - 1], 4),
        "max_ms": round(ordered[-1], 4),
    }


class Bridge:
    def __init__(self, dll, progressive):
        self.progressive = progressive
        self.dll = c.CDLL(str(dll))
        signatures = {
            "pv_abi_version": [],
            "pv_create": [c.POINTER(PTR)],
            "pv_submit_open": [PTR, c.POINTER(Open), c.POINTER(U64)],
            "pv_submit_open_progressive": [PTR, c.POINTER(Open), c.POINTER(U64)],
            "pv_get_expected_sets": [PTR, c.POINTER(U64)],
            "pv_submit": [PTR, U32, U64, c.POINTER(U64)],
            "pv_get_status": [PTR, c.POINTER(Status)],
            "pv_poll_completion": [PTR, c.POINTER(Completion)],
            "pv_request_shutdown": [PTR],
            "pv_destroy": [PTR],
        }
        for name, args in signatures.items():
            fn = getattr(self.dll, name)
            fn.argtypes, fn.restype = args, U32
        check(self.dll.pv_abi_version() == 1, "QT_ABI_VERSION")
        self.handle = PTR()
        self.pending = {}
        self.completed = 0
        self.submitted = 0
        self.submit_max_ms = 0.0
        check(self.dll.pv_create(c.byref(self.handle)) == 0, "QT_CREATE_FAILED")

    def submit(self, kind, options=None):
        request = U64()
        start = time.perf_counter()
        if kind == OPEN:
            submit = (
                self.dll.pv_submit_open_progressive
                if self.progressive
                else self.dll.pv_submit_open
            )
            code = submit(self.handle, c.byref(options), c.byref(request))
        else:
            code = self.dll.pv_submit(self.handle, kind, 0, c.byref(request))
        self.submit_max_ms = max(self.submit_max_ms, ms(start))
        check(code == OK, f"QT_SUBMIT_{kind}_{code}")
        check(request.value not in self.pending and request.value > 0, "QT_REQUEST_ID")
        self.pending[request.value] = kind
        self.submitted += 1

    def expected_sets(self):
        total = U64()
        check(self.dll.pv_get_expected_sets(self.handle, c.byref(total)) == OK, "QT_EXPECTED_SETS")
        return total.value

    def status(self):
        status = abi(Status)
        check(self.dll.pv_get_status(self.handle, c.byref(status)) == OK, "QT_STATUS")
        return status

    def poll(self):
        done = []
        for _ in range(16):
            event = abi(Completion)
            code = self.dll.pv_poll_completion(self.handle, c.byref(event))
            if code == 5:
                break
            check(code == OK, "QT_POLL")
            check(self.pending.pop(event.request_id, None) == event.command, "QT_ACK_ID")
            self.completed += 1
            done.append(event)
        return done

    def shutdown(self):
        check(self.dll.pv_request_shutdown(self.handle) == OK, "QT_SHUTDOWN")

    def destroy(self):
        check(self.dll.pv_destroy(self.handle) == OK, "QT_DESTROY")
        self.handle = PTR()


class Surface(QWidget):
    """Keep one native child HWND; DXGI stretches the fixed composition into it."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)

    def paintEvent(self, _event):
        # Never paint over the DXGI output.
        pass


class Viewport(QWidget):
    def __init__(self, count):
        super().__init__()
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Window, QColor("#151515"))
        self.setPalette(palette)
        self.setAutoFillBackground(True)
        self.surface = Surface(self)
        self.aspect = 16 / 9 * (2 if count == 2 else 1)

    def fit(self):
        width, height = self.width(), self.height()
        if width < 1 or height < 1:
            return
        w = min(width, max(1, round(height * self.aspect)))
        h = min(height, max(1, round(w / self.aspect)))
        self.surface.setGeometry((width - w) // 2, (height - h) // 2, w, h)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()


class Host(QMainWindow):
    def __init__(self, args, report):
        super().__init__()
        self.args = args
        self.report = report
        self.bridge = None
        self.phase = "setup"
        self.phase_start = time.perf_counter()
        self.phase_label = "Preparing native host…"
        self.last_label_update = self.phase_start
        self.last_beat = self.phase_start
        self.beats = {}
        self.open_start = None
        self.play_start = None
        self.cancel_start = None
        self.resize_size = None
        self.finished = False
        self.failed = False
        self.setWindowTitle("PixelScope native Qt host probe")
        self.setMinimumSize(400, 280)
        container = QWidget(self)
        layout = QVBoxLayout(container)
        self.label = QLabel("Preparing native host…")
        layout.addWidget(self.label)
        self.progress = QProgressBar(container)
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        layout.addWidget(self.progress)
        self.viewport = Viewport(len(args.videos))
        layout.addWidget(self.viewport, 1)
        self.setCentralWidget(container)
        self.resize(1100, 700)
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.setInterval(POLL_MS)
        self.timer.timeout.connect(self.tick)

    def phase_to(self, phase, label):
        self.phase = phase
        self.phase_start = time.perf_counter()
        self.phase_label = label
        self.last_label_update = self.phase_start
        self.label.setText(label)
        busy_phases = (
            "opening",
            "first_frame",
            "closing",
            "shutdown",
            "cancel_open",
            "failed_shutdown",
        )
        self.progress.setVisible(phase in busy_phases)

    def begin(self):
        try:
            self.hwnd = int(self.viewport.surface.winId())
            check(self.hwnd != 0, "QT_CHILD_HWND")
            self.bridge = Bridge(self.args.dll, not self.args.eager)
            opts = abi(Open)
            opts.mode = {"sw": 0, "render": 2}[self.args.mode]
            opts.stream_count = len(self.args.videos)
            opts.index_seconds = self.args.seconds
            opts.cache_mib = 128
            opts.preview = int(self.args.preview)
            opts.hwnd = self.hwnd if opts.mode == 2 else None
            for index, path in enumerate(self.args.videos):
                opts.paths[index] = str(path)
            self.open_start = time.perf_counter()
            self.phase_to("opening", "Opening / indexing…")
            self.last_beat = time.perf_counter()
            self.bridge.submit(OPEN, opts)
            self.timer.start()
        except Exception as exc:
            self.fail(exc)

    def beat(self):
        now = time.perf_counter()
        values = self.beats.setdefault(self.phase, [])
        if len(values) < MAX_HEARTBEATS:
            values.append((now - self.last_beat) * 1000)
        self.last_beat = now
        if self.phase != "playback" and now - self.last_label_update >= 0.25:
            self.label.setText(f"{self.phase_label} ({now - self.phase_start:.1f} s)")
            self.last_label_update = now

    def enter_shutdown(self, phase="shutdown"):
        if self.phase in ("shutdown", "cancel_open", "failed_shutdown"):
            return
        self.phase_to(phase, "Closing / releasing native resources…")
        self.bridge.shutdown()

    def fail(self, exc):
        if not self.failed:
            self.report["rejected_reasons"].append(str(exc))
        self.failed = True
        if not self.bridge or not self.bridge.handle:
            self.finish()
            return
        if self.phase != "failed_shutdown":
            self.phase_to("failed_shutdown", "Error; waiting for native cleanup…")
            self.bridge.shutdown()
            self.timer.start()

    def closeEvent(self, event):
        if self.finished:
            event.accept()
            return
        event.ignore()
        if self.bridge and self.bridge.handle:
            if self.phase not in ("closing", "shutdown", "cancel_open", "failed_shutdown"):
                self.fail(RuntimeError("QT_USER_CANCELLED"))
        else:
            self.fail(RuntimeError("QT_USER_CANCELLED"))

    def on_completion(self, event):
        if event.command == OPEN:
            self.report["open_outcome"] = int(event.outcome)
            self.report["open_ms"] = round(ms(self.open_start), 4)
        if self.phase in ("cancel_open", "failed_shutdown"):
            if event.outcome not in (OK, CANCELLED):
                self.report["rejected_reasons"].append("QT_UNEXPECTED_CANCEL_OUTCOME")
                self.failed = True
            return
        check(event.outcome == OK, f"QT_COMMAND_{event.command}_OUTCOME_{event.outcome}")
        if event.command == CLOSE:
            self.report["close_ms"] = round(ms(self.phase_start), 4)
            self.enter_shutdown()

    def verify_resize(self, status):
        surface = self.viewport.surface
        check(int(surface.winId()) == self.hwnd, "QT_HWND_CHANGED")
        if not self.report["resize_requested"] and status.play_accepted > 0:
            self.resize_size = (surface.width(), surface.height())
            self.resize(max(400, self.width() - 100), max(280, self.height() - 70))
            self.report["resize_requested"] = True
        elif self.resize_size is not None:
            size = (surface.width(), surface.height())
            if size != self.resize_size and min(size) > 0:
                self.report["resize_verified"] = True

    def update_playback(self, status):
        if status.play_accepted > 0 and self.report["first_frame_ms"] is None:
            self.report["first_frame_ms"] = round(ms(self.open_start), 4)
            self.report["play_to_first_frame_ms"] = round(ms(self.play_start), 4)
            self.report["verified_at_first_frame"] = status.indexed_sets
            self.report["startup_target_met"] = self.report["first_frame_ms"] <= 3000
            self.phase_to("playback", "Playing — resize or move this window")
        self.verify_resize(status)
        if status.state != ENDED:
            return
        for name in (
            "indexed_sets",
            "play_sets",
            "play_accepted",
            "play_presented",
            "play_dropped",
            "queue_peak_sets",
            "play_wall_s",
        ):
            self.report[name] = getattr(status, name)
        fps = status.play_presented / status.play_wall_s if status.play_wall_s else 0
        self.report["play_present_fps"] = round(fps, 4)
        self.report["playback_target_met"] = (
            self.args.mode == "render"
            and not self.args.preview
            and status.width == 3840
            and status.height == 2160
            and self.args.seconds >= 60
            and status.play_dropped == 0
            and status.play_wall_s >= self.args.seconds - 0.001
            and abs(fps - status.fps) <= status.fps * 0.005
        )
        check(
            status.play_sets == status.indexed_sets == self.report["expected_sets"],
            "QT_PLAY_SET_COUNT",
        )
        check(status.play_accepted + status.play_dropped == status.play_sets, "QT_PLAY_ACCOUNTING")
        check(status.queue_peak_sets <= 2, "QT_QUEUE_DEPTH")
        if self.args.mode == "render":
            check(status.play_presented == status.play_accepted, "QT_RENDER_ACCOUNTING")
            check(self.report["resize_verified"], "QT_RESIZE_NOT_VERIFIED")
        check(self.report["first_frame_ms"] is not None, "QT_FIRST_FRAME_MISSING")
        self.phase_to("closing", "Closing video…")
        self.bridge.submit(CLOSE)

    def tick(self):
        try:
            self.beat()
            for event in self.bridge.poll():
                self.on_completion(event)
            status = self.bridge.status()
            if status.state == STOPPED:
                self.finish_stopped(status)
                return
            if self.phase == "opening":
                if self.args.cancel_open and (
                    status.state == OPENING or self.report["open_outcome"] == OK
                ):
                    self.report["cancel_active_open"] = status.state == OPENING
                    self.cancel_start = time.perf_counter()
                    self.enter_shutdown("cancel_open")
                elif self.report["open_outcome"] == OK and status.state == READY:
                    self.report["verified_at_open"] = status.indexed_sets
                    self.report["expected_sets"] = self.bridge.expected_sets()
                    check(self.report["expected_sets"] >= status.indexed_sets > 0, "QT_INDEX_COUNT")
                    if not self.args.eager:
                        check(status.indexed_sets == 1, "QT_PROGRESSIVE_OPEN_NOT_BOUNDED")
                    if self.args.mode == "render":
                        check(status.renderer_attached, "QT_RENDERER_NOT_ATTACHED")
                    cols = 1 if len(self.args.videos) == 1 else 2
                    rows = 1 if len(self.args.videos) <= 2 else 2
                    self.viewport.aspect = status.width * cols / (status.height * rows)
                    self.viewport.fit()
                    self.play_start = time.perf_counter()
                    self.phase_to("first_frame", "Waiting for first frame…")
                    self.bridge.submit(PLAY)
            elif self.phase in ("first_frame", "playback"):
                self.update_playback(status)
            if status.state == FAULTED and self.phase not in ("cancel_open", "failed_shutdown"):
                raise RuntimeError("QT_ENGINE_FAULT")
        except Exception as exc:
            self.fail(exc)

    def finish_stopped(self, status):
        # STOPPED is published under the same lock as final completions.
        # Even an accounting failure must not leak a physically stopped session.
        try:
            for event in self.bridge.poll():
                self.on_completion(event)
            check(not self.bridge.pending, "QT_UNREAD_COMPLETION")
            check(not status.renderer_attached and not status.error, "QT_STOPPED_STATE")
            if self.phase == "cancel_open":
                check(self.report["open_outcome"] in (OK, CANCELLED), "QT_CANCEL_ACK")
                self.report["cancel_ms"] = round(ms(self.cancel_start), 4)
                self.report["cancel_verified"] = self.report["open_outcome"] == CANCELLED
            elif self.phase == "shutdown":
                self.report["shutdown_ms"] = round(ms(self.phase_start), 4)
            elif not self.failed:
                raise RuntimeError("QT_UNEXPECTED_STOPPED")
        except Exception as exc:
            self.failed = True
            self.report["rejected_reasons"].append(str(exc))
        self.bridge.destroy()
        self.finish()

    def finish(self):
        self.timer.stop()
        self.report["heartbeat"] = {key: summary(value) for key, value in self.beats.items()}
        self.report["heartbeat_max_ms"] = max(
            (max(values) for values in self.beats.values() if values), default=0
        )
        if self.bridge:
            self.report["submitted"] = self.bridge.submitted
            self.report["completions"] = self.bridge.completed
            self.report["submit_max_ms"] = round(self.bridge.submit_max_ms, 4)
        self.report["completed"] = not self.failed
        self.finished = True
        self.close()
        QApplication.instance().exit(0 if self.report["completed"] else 2)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dll", type=Path, required=True)
    parser.add_argument("--mode", choices=("sw", "render"), default="render")
    parser.add_argument("--seconds", type=int, required=True)
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--eager", action="store_true")
    parser.add_argument("--cancel-open", action="store_true")
    parser.add_argument("videos", nargs="+", type=Path)
    args = parser.parse_args()
    report = {
        "schema": 1,
        "mode": args.mode,
        "stream_count": len(args.videos),
        "seconds": args.seconds,
        "preview": args.preview,
        "cancel_open": args.cancel_open,
        "progressive": not args.eager,
        "verified_at_open": None,
        "verified_at_first_frame": None,
        "expected_sets": None,
        "startup_target_met": False,
        "completed": False,
        "rejected_reasons": [],
        "open_outcome": None,
        "open_ms": None,
        "first_frame_ms": None,
        "play_to_first_frame_ms": None,
        "close_ms": None,
        "shutdown_ms": None,
        "cancel_ms": None,
        "cancel_active_open": False,
        "cancel_verified": False,
        "resize_requested": False,
        "resize_verified": False,
        "playback_target_met": False,
    }
    result = 2
    try:
        check(1 <= len(args.videos) <= 4 and 1 <= args.seconds <= 600, "QT_INPUT_RANGE")
        check((c.sizeof(Open), c.sizeof(Status), c.sizeof(Completion)) == (72, 288, 152), "QT_ABI")
        args.dll = args.dll.resolve()
        with os.add_dll_directory(str(args.dll.parent)):
            app = QApplication(sys.argv[:1])
            app.setQuitOnLastWindowClosed(False)
            host = Host(args, report)
            host.show()
            QTimer.singleShot(0, host.begin)
            result = app.exec()
    except Exception as exc:
        report["rejected_reasons"].append(str(exc))
    print(json.dumps(report, ensure_ascii=True, allow_nan=False))
    return result


if __name__ == "__main__":
    sys.exit(main())
