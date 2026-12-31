"""Actual Windows SW bridge: atomic local evidence, playback and shutdown."""

import argparse
import ctypes as c
import os
import time
from pathlib import Path

from bridge_ctypes_smoke import PTR, U32, U64, Completion, Open, Status, abi


def run(dll, sdk, paths):
    with os.add_dll_directory(str(dll.parent)), os.add_dll_directory(str(sdk)):
        lib = c.CDLL(str(dll))
        for name, args in {
            "pv_create": [c.POINTER(PTR)],
            "pv_submit_open_local_proof": [PTR, c.POINTER(Open), c.POINTER(U64)],
            "pv_get_status_with_local_proof": [
                PTR,
                c.POINTER(Status),
                c.POINTER(U32),
                c.POINTER(U64),
            ],
            "pv_get_expected_sets": [PTR, c.POINTER(U64)],
            "pv_submit": [PTR, U32, U64, c.POINTER(U64)],
            "pv_poll_completion": [PTR, c.POINTER(Completion)],
            "pv_request_shutdown": [PTR],
            "pv_destroy": [PTR],
        }.items():
            fn = getattr(lib, name)
            fn.argtypes, fn.restype = args, U32
        session = PTR()
        assert lib.pv_create(c.byref(session)) == 0

        def status():
            s, local, count = abi(Status), U32(), U64()
            get_status = lib.pv_get_status_with_local_proof
            assert get_status(session, c.byref(s), c.byref(local), c.byref(count)) == 0
            assert local.value in (0, 1)
            if local.value:
                assert s.has_position and s.position >= s.indexed_sets and count.value > 0
            return s, bool(local.value), count.value

        def wait(pred):
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                snap = status()
                assert snap[0].state != 6, snap[0].error
                if pred(snap):
                    return snap
                time.sleep(0.001)
            raise RuntimeError("LOCAL_BRIDGE_TIMEOUT")

        def complete(rid):
            def done(_snap):
                raw = abi(Completion)
                code = lib.pv_poll_completion(session, c.byref(raw))
                assert code in (0, 5)
                if code == 0:
                    assert raw.request_id == rid.value and raw.outcome == 0, raw.error
                    return True
                return False

            wait(done)

        def command(kind, ordinal=0):
            rid = U64()
            assert lib.pv_submit(session, kind, ordinal, c.byref(rid)) == 0
            complete(rid)

        try:
            opts = abi(Open)
            opts.mode, opts.stream_count, opts.index_seconds = 0, len(paths), 0
            for i, path in enumerate(paths):
                opts.paths[i] = str(path)
            rid = U64()
            assert lib.pv_submit_open_local_proof(session, c.byref(opts), c.byref(rid)) == 0
            complete(rid)
            expected = U64()
            assert lib.pv_get_expected_sets(session, c.byref(expected)) == 0
            target = expected.value * 3 // 4
            command(4, target)
            s, local, count = wait(lambda v: v[0].state == 4 and v[0].position == target)
            assert local and count and s.indexed_sets < target
            command(2)
            s, local, _ = wait(lambda v: v[0].play_accepted >= 1)
            assert s.position >= target + 1 and s.position < expected.value
            # Shutdown while local evidence is outstanding.
            assert lib.pv_request_shutdown(session) == 0
            s, local, count = status()
            assert not local and count == 0
            wait(lambda v: v[0].state == 10)
            s, local, count = status()
            assert not local and count == 0 and not s.has_position
        finally:
            lib.pv_request_shutdown(session)
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                raw = abi(Completion)
                code = lib.pv_poll_completion(session, c.byref(raw))
                if status()[0].state == 10 and code == 5:
                    break
                time.sleep(0.002)
            assert lib.pv_destroy(session) == 0
    print("Local proof SW bridge playback/shutdown PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dll", type=Path, required=True)
    parser.add_argument("--sdk-bin", type=Path, required=True)
    parser.add_argument("paths", nargs="+", type=Path)
    args = parser.parse_args()
    run(args.dll.resolve(), args.sdk_bin.resolve(), [p.resolve() for p in args.paths])
