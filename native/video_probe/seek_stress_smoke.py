"""Actual DLL exact SEEK/PLAY/PAUSE regression; SW CI, HW owner optional."""

import argparse
import ctypes as c
import json
import os
import random
import time
from pathlib import Path

from bridge_ctypes_smoke import PTR, U32, U64, Completion, Open, Status, abi


def run(dll, video, sdk_bin, mode, seeds, iterations, fixture, play_max):
    with os.add_dll_directory(str(dll.parent)), os.add_dll_directory(str(sdk_bin)):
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
        for seed in seeds:
            rng = random.Random(seed)
            handle = PTR()
            assert lib.pv_create(c.byref(handle)) == 0
            report = {"seed": seed, "mode": mode, "pass": False}
            step = -1
            target = None

            def status(handle=handle):
                s = abi(Status)
                assert lib.pv_get_status(handle, c.byref(s)) == 0
                return s

            def wait(predicate, timeout=60):
                deadline = time.monotonic() + timeout
                while time.monotonic() < deadline:
                    s = status()
                    assert s.state != 6, s.error
                    if predicate(s):
                        return s
                    time.sleep(0.002)
                raise RuntimeError("seek stress timeout")

            def complete(request, handle=handle):
                def poll(_):
                    done = abi(Completion)
                    code = lib.pv_poll_completion(handle, c.byref(done))
                    assert code in (0, 5), code
                    if code == 0:
                        assert done.request_id == request.value, done.request_id
                        assert done.outcome == 0, done.error
                        return True
                    return False

                return wait(poll)

            def command(kind, ordinal=0, handle=handle):
                request = U64()
                assert lib.pv_submit(handle, kind, ordinal, c.byref(request)) == 0
                complete(request)

            try:
                opts = abi(Open)
                opts.stream_count, opts.index_seconds, opts.cache_mib = 1, 0, 128
                opts.mode = mode
                opts.paths[0] = str(video)
                request = U64()
                started = time.monotonic()
                assert lib.pv_submit_open_progressive(handle, c.byref(opts), c.byref(request)) == 0
                complete(request)
                report["open_ms"] = round((time.monotonic() - started) * 1000, 2)
                count, original = U64(), U64()
                assert lib.pv_get_expected_sets(handle, c.byref(count)) == 0
                assert lib.pv_get_container_sets(handle, c.byref(original)) == 0
                report.update(
                    container=original.value,
                    expected=count.value,
                    ready_indexed=status().indexed_sets,
                )
                assert count.value > 1
                if fixture:
                    assert (original.value, count.value, status().indexed_sets) == (96, 95, 1)
                for step in range(iterations):
                    before = status()
                    # Start with an unindexed jump, then mix local/far/last targets.
                    choice = step % 5
                    if choice == 0:
                        target = rng.randrange(count.value)
                    elif choice == 1:
                        target = max(
                            0, min(count.value - 1, before.position + rng.randint(-30, 30))
                        )
                    elif choice == 2:
                        target = count.value - 1
                    elif choice == 3:
                        target = max(0, before.position - rng.randint(1, 30))
                    else:
                        target = rng.randrange(count.value)
                    command(4, target)
                    wait(
                        lambda s, target=target, accepted=before.accepted: s.state == 4
                        and s.has_position
                        and s.position == target
                        and s.accepted > accepted
                    )
                    if rng.random() < 0.25:
                        command(2)
                        # Actual GPU owner can increase stress duration independently.
                        time.sleep(rng.uniform(0.05, play_max))
                        command(3)
                        paused = wait(lambda s: s.state in (4, 5))
                        if target < count.value - 1:
                            assert paused.has_position and paused.position >= target, (
                                "position rewound after play/pause",
                                target,
                                paused.position,
                            )
                command(4, count.value - 1)
                final = wait(lambda s, last=count.value - 1: s.state == 4 and s.position == last)
                assert final.indexed_sets == count.value
                report.update(pass_=True, steps=iterations, final_position=final.position)
                report["pass"] = report.pop("pass_")
            except Exception as error:
                s = status()
                report.update(
                    step=step,
                    target=target,
                    position=s.position,
                    indexed=s.indexed_sets,
                    state=s.state,
                    error=str(error),
                    native_error=s.error.decode(errors="replace"),
                )
                raise
            finally:
                print(json.dumps(report), flush=True)
                assert lib.pv_request_shutdown(handle) == 0
                deadline = time.monotonic() + 30
                while status().state != 10 and time.monotonic() < deadline:
                    time.sleep(0.005)
                assert status().state == 10 and lib.pv_destroy(handle) == 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dll", type=Path, required=True)
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--sdk-bin", type=Path, required=True)
    parser.add_argument("--mode", choices=("sw", "hw"), default="sw")
    parser.add_argument("--seeds", type=int, nargs="+", default=[17, 41, 83])
    parser.add_argument("--iterations", type=int, default=100)
    parser.add_argument("--fixture", action="store_true")
    parser.add_argument("--play-max-seconds", type=float, default=0.20)
    args = parser.parse_args()
    if not 0.05 <= args.play_max_seconds <= 1.2 or not 1 <= args.iterations <= 1000:
        parser.error("play maximum must be 0.05–1.2 s; iterations 1–1000")
    run(
        args.dll.resolve(),
        args.video.resolve(),
        args.sdk_bin.resolve(),
        int(args.mode == "hw"),
        args.seeds,
        args.iterations,
        args.fixture,
        args.play_max_seconds,
    )
