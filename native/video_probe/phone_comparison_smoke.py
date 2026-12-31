"""Windows bridge regression: actual unequal CFR/VFR software sources, not GPU qualification."""

import argparse
import ctypes as c
import os
import time
from pathlib import Path

from bridge_ctypes_smoke import PTR, U32, U64, Completion, Open, Status, abi


def run(dll, sdk_bin, paths, expected):
    with os.add_dll_directory(str(dll.parent)), os.add_dll_directory(str(sdk_bin)):
        lib = c.CDLL(str(dll))
        for name, args in {
            "pv_create": [c.POINTER(PTR)],
            "pv_submit_open_phone_compare": [PTR, c.POINTER(Open), c.POINTER(U64)],
            "pv_get_expected_sets": [PTR, c.POINTER(U64)],
            "pv_submit": [PTR, U32, U64, c.POINTER(U64)],
            "pv_get_status": [PTR, c.POINTER(Status)],
            "pv_poll_completion": [PTR, c.POINTER(Completion)],
            "pv_request_shutdown": [PTR],
            "pv_destroy": [PTR],
        }.items():
            fn = getattr(lib, name)
            fn.argtypes, fn.restype = args, U32
        session = PTR()
        assert lib.pv_create(c.byref(session)) == 0

        def status():
            s = abi(Status)
            assert lib.pv_get_status(session, c.byref(s)) == 0
            return s

        def wait(predicate, timeout=30):
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if predicate():
                    return
                s = status()
                assert s.state != 6, s.error
                time.sleep(0.002)
            raise RuntimeError("phone comparison timeout")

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

        try:
            for duration, count in ((0, expected), (1, min(30, expected))):
                opts = abi(Open)
                opts.mode, opts.stream_count, opts.index_seconds = 0, len(paths), duration
                for i, path in enumerate(paths):
                    opts.paths[i] = str(path)
                request = U64()
                assert (
                    lib.pv_submit_open_phone_compare(session, c.byref(opts), c.byref(request)) == 0
                )
                complete(request)
                actual = U64()
                assert lib.pv_get_expected_sets(session, c.byref(actual)) == 0
                assert actual.value == count, (actual.value, count)
                command(4, count - 2)
                wait(lambda count=count: status().state == 4 and status().position == count - 2)
                command(4, 2)
                wait(lambda: status().state == 4 and status().position == 2)
                command(2)
                wait(lambda: status().state == 5)
                s = status()
                assert s.position == count - 1 and s.indexed_sets == count
                command(4, count - 2)
                wait(lambda count=count: status().state == 4 and status().position == count - 2)
                command(6)
        finally:
            assert lib.pv_request_shutdown(session) == 0
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                done = abi(Completion)
                code = lib.pv_poll_completion(session, c.byref(done))
                assert code in (0, 5)
                if status().state == 10 and code == 5:
                    break
                time.sleep(0.002)
            assert status().state == 10
            assert lib.pv_destroy(session) == 0
    print("Phone comparison SW: unequal sources, full/prefix, seek/back/play/EOF PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dll", type=Path, required=True)
    parser.add_argument("--sdk-bin", type=Path, required=True)
    parser.add_argument("--expected", type=int, required=True)
    parser.add_argument("paths", type=Path, nargs="+")
    args = parser.parse_args()
    run(
        args.dll.resolve(), args.sdk_bin.resolve(), [p.resolve() for p in args.paths], args.expected
    )
