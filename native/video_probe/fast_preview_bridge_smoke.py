"""Standalone opt-in bridge smoke; no Python UI or GPU qualification."""

import argparse
import ctypes as c
import os
import time
from pathlib import Path

from bridge_ctypes_smoke import PTR, U32, U64, Completion, Open, Status, abi


def run(dll, video, sdk_bin):
    with os.add_dll_directory(str(dll.parent)), os.add_dll_directory(str(sdk_bin)):
        lib = c.CDLL(str(dll))
        for name, args in {
            "pv_abi_version": [],
            "pv_create": [c.POINTER(PTR)],
            "pv_submit_open_progressive": [PTR, c.POINTER(Open), c.POINTER(U64)],
            "pv_submit_open_fast_preview": [PTR, c.POINTER(Open), c.POINTER(U64)],
            "pv_get_expected_sets": [PTR, c.POINTER(U64)],
            "pv_submit": [PTR, U32, U64, c.POINTER(U64)],
            "pv_get_status": [PTR, c.POINTER(Status)],
            "pv_get_status_with_preview": [PTR, c.POINTER(Status), c.POINTER(U32), c.POINTER(U64)],
            "pv_poll_completion": [PTR, c.POINTER(Completion)],
            "pv_request_shutdown": [PTR],
            "pv_destroy": [PTR],
        }.items():
            fn = getattr(lib, name)
            fn.argtypes, fn.restype = args, U32
        assert lib.pv_abi_version() == 1
        session = PTR()
        assert lib.pv_create(c.byref(session)) == 0

        def status():
            s, marker, ordinal = abi(Status), U32(), U64()
            assert (
                lib.pv_get_status_with_preview(
                    session, c.byref(s), c.byref(marker), c.byref(ordinal)
                )
                == 0
            )
            assert marker.value in (0, 1)
            assert marker.value or ordinal.value == 0
            return s, ordinal.value if marker.value else None

        def wait(predicate):
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                if predicate():
                    return
                s, _ = status()
                assert s.state != 6, s.error
                time.sleep(0.002)
            raise RuntimeError("fast preview bridge timeout")

        def complete(request):
            def poll():
                done = abi(Completion)
                code = lib.pv_poll_completion(session, c.byref(done))
                assert code in (0, 5)
                if code == 0:
                    assert done.request_id == request.value
                    assert done.outcome == 0, done.error
                    return True
                return False

            wait(poll)

        def command(kind, ordinal=0):
            request = U64()
            assert lib.pv_submit(session, kind, ordinal, c.byref(request)) == 0
            complete(request)

        def open_clip(fn):
            opts = abi(Open)
            opts.stream_count = 1
            opts.paths[0] = str(video)
            request = U64()
            assert fn(session, c.byref(opts), c.byref(request)) == 0
            complete(request)
            expected = U64()
            assert lib.pv_get_expected_sets(session, c.byref(expected)) == 0
            return expected.value

        try:
            invalid = abi(Open)
            invalid.stream_count, invalid.index_seconds = 1, 1
            invalid.paths[0] = str(video)
            rejected = U64(123)
            assert (
                lib.pv_submit_open_fast_preview(session, c.byref(invalid), c.byref(rejected)) == 1
            )
            assert rejected.value == 0
            count = open_clip(lib.pv_submit_open_fast_preview)
            assert count >= 60
            command(4, 0)
            wait(lambda: status()[0].state == 4)
            baseline, candidate = status()
            assert baseline.position == 0 and baseline.indexed_sets == 1 and candidate is None
            target = count * 3 // 4
            command(4, target)
            wait(lambda: status()[0].state == 4 and status()[1] == target)
            s, candidate = status()
            assert candidate == target
            assert s.position == 0 and s.indexed_sets == 1
            assert s.accepted == baseline.accepted
            legacy = abi(Status)
            assert lib.pv_get_status(session, c.byref(legacy)) == 0
            assert legacy.position == 0 and legacy.indexed_sets == 1
            command(2)
            wait(lambda: status()[0].state == 5)
            s, candidate = status()
            assert candidate is None
            assert s.position == count - 1 and s.indexed_sets == count
            assert s.play_accepted == count - target and s.play_dropped == 0
            command(6)
            assert status()[1] is None
            assert open_clip(lib.pv_submit_open_progressive) == count
            command(4, target)
            wait(lambda: status()[0].state == 4 and status()[0].position == target)
            assert status()[1] is None
        finally:
            assert lib.pv_request_shutdown(session) == 0
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                done = abi(Completion)
                code = lib.pv_poll_completion(session, c.byref(done))
                assert code in (0, 5)
                if status()[0].state == 10 and code == 5:
                    break
                time.sleep(0.002)
            assert status()[0].state == 10
            assert lib.pv_destroy(session) == 0
    print("Fast preview bridge SW PASS: separate preview, verified playback, legacy reopen")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dll", type=Path, required=True)
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--sdk-bin", type=Path, required=True)
    args = parser.parse_args()
    run(args.dll.resolve(), args.video.resolve(), args.sdk_bin.resolve())
