"""Actual Windows aligned OPEN, decoded seed PTS and common-range proof (SW)."""

import argparse
import ctypes as c
import json
import os
import subprocess
import time
from pathlib import Path

from bridge_ctypes_smoke import PTR, U32, U64, Completion, Open, Status, abi


def run(dll, ffprobe, videos):
    timestamps = []
    for video in videos:
        data = json.loads(
            subprocess.check_output(
                [
                    str(ffprobe),
                    "-v",
                    "error",
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "frame=best_effort_timestamp_time",
                    "-of",
                    "json",
                    str(video),
                ]
            )
        )
        timestamps.append([float(frame["best_effort_timestamp_time"]) for frame in data["frames"]])
    assert [len(pts) for pts in timestamps] == [60, 90, 120]
    assert [round(pts[0]) for pts in timestamps] == [0, 1, 2]
    with os.add_dll_directory(str(dll.parent)), os.add_dll_directory(str(ffprobe.parent)):
        lib = c.CDLL(str(dll))
        for name, args in {
            "pv_abi_version": [],
            "pv_create": [c.POINTER(PTR)],
            "pv_submit_open_aligned": [
                PTR,
                c.POINTER(Open),
                c.POINTER(c.c_int32),
                U32,
                c.POINTER(U64),
            ],
            "pv_get_alignment_seed": [PTR, U32, c.POINTER(U64), c.POINTER(c.c_double)],
            "pv_get_expected_sets": [PTR, c.POINTER(U64)],
            "pv_submit": [PTR, U32, U64, c.POINTER(U64)],
            "pv_get_status": [PTR, c.POINTER(Status)],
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
            result = abi(Status)
            assert lib.pv_get_status(session, c.byref(result)) == 0
            return result

        def wait(predicate, fail_on_fault=True):
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                result = predicate()
                if result:
                    return result
                if fail_on_fault:
                    current = status()
                    assert current.state != 6, current.error
                time.sleep(0.002)
            raise RuntimeError("alignment timeout")

        def complete(request, outcome=0):
            def poll():
                done = abi(Completion)
                code = lib.pv_poll_completion(session, c.byref(done))
                assert code in (0, 5), code
                if code == 0:
                    assert done.request_id == request.value and done.outcome == outcome, done.error
                    return done
                return None

            return wait(poll, fail_on_fault=False)

        def command(kind, ordinal=0):
            request = U64()
            assert lib.pv_submit(session, kind, ordinal, c.byref(request)) == 0
            complete(request)

        def open_aligned(values, outcome=0):
            options = abi(Open)
            options.stream_count, options.index_seconds, options.cache_mib = 3, 3, 0
            for i, video in enumerate(videos):
                options.paths[i] = str(video)
            offsets = (c.c_int32 * 3)(*values)
            request = U64()
            assert (
                lib.pv_submit_open_aligned(session, c.byref(options), offsets, 3, c.byref(request))
                == 0
            )
            # Submission copied caller-owned offset storage.
            offsets[:] = [0, 0, 0]
            return complete(request, outcome)

        try:
            failure = open_aligned((0, 300, 0), outcome=2)
            assert failure.error == b"ALIGNMENT_NO_OVERLAP", failure.error
            ordinal, pts = U64(), c.c_double()
            assert lib.pv_get_alignment_seed(session, 0, c.byref(ordinal), c.byref(pts)) == 3
            command(6)
            open_aligned((0, 3, -2))
            count = U64()
            assert lib.pv_get_expected_sets(session, c.byref(count)) == 0
            assert count.value == 58
            assert status().indexed_sets == 1
            for i, start in enumerate((2, 5, 0)):
                assert lib.pv_get_alignment_seed(session, i, c.byref(ordinal), c.byref(pts)) == 0
                assert ordinal.value == start
                assert abs(pts.value - timestamps[i][start]) < 0.00001
            for target in (57, 0, 20, 3, 57):
                command(4, target)
                wait(lambda target=target: status().state == 4 and status().position == target)
            command(2)
            wait(lambda: status().state == 5)
            final = status()
            assert final.position == 57 and final.indexed_sets == 58
            assert final.play_sets == final.play_accepted == 58 and final.play_dropped == 0
            assert final.play_presented == 0
            command(6)
            assert lib.pv_get_alignment_seed(session, 0, c.byref(ordinal), c.byref(pts)) == 3
        finally:
            assert lib.pv_request_shutdown(session) == 0
            wait(lambda: status().state == 10)
            assert lib.pv_destroy(session) == 0
        print(json.dumps({"pass": True, "starts": [2, 5, 0], "sets": 58, "dropped": 0}))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dll", type=Path, required=True)
    p.add_argument("--ffprobe", type=Path, required=True)
    p.add_argument("--video", type=Path, action="append", required=True)
    a = p.parse_args()
    assert len(a.video) == 3
    run(a.dll.resolve(), a.ffprobe.resolve(), [video.resolve() for video in a.video])
