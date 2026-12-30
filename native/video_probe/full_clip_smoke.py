"""Candidate Windows SW bridge test: bounded whole-clip VFR, no GPU claim."""

import argparse
import ctypes as c
import json
import os
import subprocess
import time
from pathlib import Path

from bridge_ctypes_smoke import PTR, U32, U64, Completion, Open, Status, abi


def run(dll: Path, video: Path, ffprobe: Path, single: bool = False, removed: int = 0) -> None:
    info = json.loads(
        subprocess.check_output(
            [
                str(ffprobe),
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=nb_frames:frame=best_effort_timestamp_time,duration_time",
                "-of",
                "json",
                str(video),
            ]
        )
    )
    frames = info["frames"]
    container = int(info["streams"][0]["nb_frames"])
    count = len(frames)
    pts = [float(frame["best_effort_timestamp_time"]) for frame in frames]
    gaps = [b - a for a, b in zip(pts[:-1], pts[1:], strict=True)]
    assert container - count == removed, "fixture must have the intended edit-list shortfall"
    if removed:
        assert container == 12
    elif single:
        assert count == 1
    else:
        assert count > 3
        assert min(gaps) > 0 and max(gaps) - min(gaps) > 0.01, "fixture must be real VFR"
    with os.add_dll_directory(str(dll.parent)), os.add_dll_directory(str(ffprobe.parent)):
        lib = c.CDLL(str(dll))
        for name, args in {
            "pv_abi_version": [],
            "pv_create": [c.POINTER(PTR)],
            "pv_submit_open_progressive": [PTR, c.POINTER(Open), c.POINTER(U64)],
            "pv_get_expected_sets": [PTR, c.POINTER(U64)],
            "pv_get_container_sets": [PTR, c.POINTER(U64)],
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
            s = abi(Status)
            assert lib.pv_get_status(session, c.byref(s)) == 0
            return s

        def wait(predicate, timeout=30.0, allow_fault=False):
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if predicate():
                    return
                s = status()
                assert allow_fault or s.state != 6, s.error
                time.sleep(0.002)
            raise RuntimeError("full clip bridge timeout")

        def complete(request, reject=False):
            def poll():
                done = abi(Completion)
                code = lib.pv_poll_completion(session, c.byref(done))
                assert code in (0, 5)
                if code == 0:
                    assert done.request_id == request.value
                    if reject:
                        assert done.outcome == 2 and done.error == b"FULL_CLIP_FRAME_COUNT_MISMATCH"
                    else:
                        assert done.outcome == 0, done.error
                    return True
                return False

            wait(poll, allow_fault=reject)

        def command(kind, ordinal=0):
            request = U64()
            assert lib.pv_submit(session, kind, ordinal, c.byref(request)) == 0
            complete(request)

        try:
            opts = abi(Open)
            opts.stream_count, opts.index_seconds = 1, 0
            opts.paths[0] = str(video)
            request = U64()
            assert lib.pv_submit_open_progressive(session, c.byref(opts), c.byref(request)) == 0
            complete(request, reject=removed > 2)
            if removed > 2:
                print(f"Edit-list shortfall rejected: container={container}, decoded={count}")
                return
            expected = U64()
            assert lib.pv_get_expected_sets(session, c.byref(expected)) == 0
            original = U64()
            assert lib.pv_get_container_sets(session, c.byref(original)) == 0
            assert original.value == container
            assert expected.value == count
            assert status().indexed_sets == 1, "complete MP4 index must seed only at OPEN"
            command(2)
            wait(lambda: status().state == 5, timeout=pts[-1] - pts[0] + 30)
            s = status()
            assert s.position == count - 1 and s.indexed_sets == count
            assert s.play_sets == s.play_accepted == count
            assert s.play_dropped == s.play_presented == 0
            assert s.play_wall_s >= pts[-1] - pts[0] - 0.02, "must honor actual source PTS"
            assert s.play_wall_s <= pts[-1] - pts[0] + 2
            # Replaying from ENDED must restart at frame zero and produce the same
            # immutable playable count, without a phantom tail.
            if removed:
                command(2)
                wait(lambda: status().state == 5, timeout=pts[-1] - pts[0] + 30)
                replay = status()
                assert replay.position == count - 1 and replay.indexed_sets == count
                assert replay.play_sets == replay.play_accepted == 2 * count
                assert lib.pv_get_expected_sets(session, c.byref(expected)) == 0
                assert lib.pv_get_container_sets(session, c.byref(original)) == 0
                assert expected.value == count and original.value == container
            if count > 1:
                command(4, count - 2)
                wait(lambda: status().state == 4 and status().position == count - 2)
            command(4, count - 1)
            wait(lambda: status().state == 4 and status().position == count - 1)
        finally:
            assert lib.pv_request_shutdown(session) == 0
            deadline = time.monotonic() + 30
            while status().state != 10 and time.monotonic() < deadline:
                time.sleep(0.005)
            assert status().state == 10 and lib.pv_destroy(session) == 0
    if removed:
        print(f"Edited full clip SW PASS: container={container}, playable={count}")
    elif single:
        print("Full clip SW single-frame EOF PASS")
    else:
        print(f"Full clip SW VFR PASS: {count} frames, PTS gap {min(gaps):.4f}..{max(gaps):.4f}s")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dll", type=Path, required=True)
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--ffprobe", type=Path, required=True)
    parser.add_argument("--single", action="store_true")
    parser.add_argument("--removed", type=int, choices=(1, 2, 3), default=0)
    args = parser.parse_args()
    run(args.dll.resolve(), args.video.resolve(), args.ffprobe.resolve(), args.single, args.removed)
