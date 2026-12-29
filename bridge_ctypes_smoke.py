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


def run(dll, video):
    assert (c.sizeof(Open), c.sizeof(Status), c.sizeof(Completion)) == (72, 288, 152)
    with os.add_dll_directory(str(dll.parent)):
        lib = c.CDLL(str(dll))
        for name, args in {
            "pv_abi_version": [],
            "pv_create": [c.POINTER(PTR)],
            "pv_submit_open": [PTR, c.POINTER(Open), c.POINTER(U64)],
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

        def complete(request):
            def poll():
                done = abi(Completion)
                code = lib.pv_poll_completion(session, c.byref(done))
                assert code in (0, 5)
                if code == 0:
                    assert done.request_id == request.value and done.outcome == 0, done.error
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
            request = U64()
            assert lib.pv_submit_open(session, c.byref(opts), c.byref(request)) == 0
            complete(request)
            assert status().state == 1 and status().indexed_sets == 30
            command(4, 15)

            def positioned():
                s = status()
                return s.state == 4 and s.has_position and s.position == 15

            wait(positioned)
            command(6)
            assert status().state == 0
        finally:
            assert lib.pv_request_shutdown(session) == 0
            wait(lambda: status().state == 10)
            assert lib.pv_destroy(session) == 0
        print("ctypes ABI v1 software open/seek/close/shutdown PASS")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--dll", type=Path, required=True)
    p.add_argument("--video", type=Path, required=True)
    a = p.parse_args()
    run(a.dll.resolve(), a.video.resolve())
