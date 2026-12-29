"""Standalone stdlib Windows x64 ABI smoke; no Pixelscope/Python UI imports."""
import argparse
import ctypes as c
import os
import time
from pathlib import Path

U32, U64, PTR = c.c_uint32, c.c_uint64, c.c_void_p


class Open(c.Structure):
    _fields_ = [
        ("struct_size", U32),
        ("abi_version", U32),
        ("mode", U32),
        ("stream_count", U32),
        ("index_seconds", U32),
        ("cache_mib", U32),
        ("preview", U32),
        ("reserved", U32),
        ("hwnd", PTR),
        ("paths", c.c_wchar_p * 4),
    ]


class Status(c.Structure):
    _fields_ = [
        ("struct_size", U32),
        ("abi_version", U32),
        ("state", U32),
        ("renderer_attached", U32),
        ("has_position", U32),
        ("has_target", U32),
        ("width", U32),
        ("height", U32),
        ("pending_commands", U32),
        ("pending_completions", U32),
        ("outstanding_commands", U32),
        ("reserved", U32),
        ("position", U64),
        ("target", U64),
        ("indexed_sets", U64),
        ("generation", U64),
        ("accepted", U64),
        ("play_sets", U64),
        ("play_accepted", U64),
        ("play_presented", U64),
        ("play_dropped", U64),
        ("queue_peak_sets", U64),
        ("active_request_id", U64),
        ("last_completed_id", U64),
        ("fps", c.c_double),
        ("play_wall_s", c.c_double),
        ("error", c.c_char * 128),
    ]


class Completion(c.Structure):
    _fields_ = [
        ("struct_size", U32),
        ("abi_version", U32),
        ("command", U32),
        ("outcome", U32),
        ("request_id", U64),
        ("error", c.c_char * 128),
    ]


def abi(cls):
    obj = cls()
    obj.struct_size, obj.abi_version = c.sizeof(cls), 1
    return obj


def run(dll, video, progressive=False, expect_fault=False, second=None):
    assert (c.sizeof(Open), c.sizeof(Status), c.sizeof(Completion)) == (72, 288, 152)
    with os.add_dll_directory(str(dll.parent)):
        lib = c.CDLL(str(dll))
        for name, args in {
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

        def wait(predicate):
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                result = predicate()
                if result:
                    return result
                time.sleep(0.001)
            raise RuntimeError("Bridge ctypes timeout")

        def complete(request, outcomes=(0,)):
            def poll():
                done = abi(Completion)
                code = lib.pv_poll_completion(session, c.byref(done))
                assert code in (0, 5)
                if code == 0:
                    assert done.request_id == request.value and done.outcome in outcomes, done.error
                    return True
                return False

            wait(poll)

        def command(kind, ordinal=0):
            request = U64()
            assert lib.pv_submit(session, kind, ordinal, c.byref(request)) == 0
            complete(request)

        try:
            assert lib.pv_destroy(session) == 2
            opts = abi(Open)
            opts.stream_count = opts.index_seconds = 1
            opts.paths[0] = str(video)
            if second is not None:
                opts.stream_count = 2
                opts.paths[1] = str(second)
            request = U64()
            submit = lib.pv_submit_open_progressive if progressive else lib.pv_submit_open
            assert submit(session, c.byref(opts), c.byref(request)) == 0
            complete(request)
            assert status().state == 1 and status().indexed_sets == (1 if progressive else 30)
            expected = U64()
            assert lib.pv_get_expected_sets(session, c.byref(expected)) == 0
            assert expected.value == 30
            command(4, 15)

            def positioned(ordinal):
                s = status()
                return s.state == 4 and s.has_position and s.position == ordinal

            if expect_fault:
                wait(lambda: status().state == 6)
                assert status().indexed_sets == 10 and not status().has_position
                assert status().error
            else:
                wait(lambda: positioned(15))
                if progressive:
                    assert status().indexed_sets == 16
                    command(4, 4)
                    wait(lambda: positioned(4))
                    assert status().indexed_sets == 16
                    # Submit a distant unverified target followed by a known
                    # ordinal. Completions acknowledge dispatch, not presentation.
                    # The first seek may finish before supersession; the last
                    # accepted position must always be the final request.
                    distant, latest = U64(), U64()
                    assert lib.pv_submit(session, 4, 29, c.byref(distant)) == 0
                    assert lib.pv_submit(session, 4, 5, c.byref(latest)) == 0
                    complete(distant, (0, 3))
                    complete(latest)
                    wait(lambda: positioned(5))
                    assert 16 <= status().indexed_sets <= 30
                    command(4, 29)
                    wait(lambda: positioned(29))
                    assert status().indexed_sets == 30
                    command(4, 0)
                    wait(lambda: positioned(0))
                    assert status().indexed_sets == 30

            command(6)
            assert status().state == 0
        finally:
            assert lib.pv_request_shutdown(session) == 0
            wait(lambda: status().state == 10)
            assert lib.pv_destroy(session) == 0
        print(f"ctypes ABI v1 progressive={progressive} fault={expect_fault} PASS")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--dll", type=Path, required=True)
    p.add_argument("--video", type=Path, required=True)
    p.add_argument("--second", type=Path)
    p.add_argument("--progressive", action="store_true")
    p.add_argument("--expect-fault", action="store_true")
    a = p.parse_args()
    if a.expect_fault and not a.progressive:
        p.error("--expect-fault requires --progressive")
    run(a.dll.resolve(), a.video.resolve(), a.progressive, a.expect_fault, a.second)
