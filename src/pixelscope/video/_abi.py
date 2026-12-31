"""Private ctypes declarations matching the frozen Windows x64 ABI v1."""

import ctypes as c
from enum import IntEnum
from typing import Any, TypeVar, cast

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


_Structure = TypeVar("_Structure", bound=c.Structure)


def abi(cls: type[_Structure]) -> _Structure:
    obj = cls()
    raw = cast(Any, obj)
    raw.struct_size, raw.abi_version = c.sizeof(cls), 1
    return obj


class Result(IntEnum):
    OK = 0
    INVALID_ARGUMENT = 1
    BUSY = 2
    NOT_READY = 3
    INTERNAL = 4
    EMPTY = 5
    SHUTTING_DOWN = 6
    ABI_MISMATCH = 7


class Mode(IntEnum):
    SW = 0
    HW = 1
    RENDER = 2


class Command(IntEnum):
    OPEN = 1
    PLAY = 2
    PAUSE = 3
    SEEK = 4
    STOP = 5
    CLOSE = 6


class Outcome(IntEnum):
    OK = 0
    REJECTED = 1
    FAILED = 2
    SUPERSEDED = 3
    CANCELLED = 4


class State(IntEnum):
    CLOSED = 0
    READY = 1
    SEEKING = 2
    PLAYING = 3
    PAUSED = 4
    ENDED = 5
    FAULTED = 6
    OPENING = 7
    CLOSING = 8
    SHUTTING_DOWN = 9
    STOPPED = 10


class VideoError(RuntimeError):
    """Stable diagnostic code with optional trusted host-generated detail."""

    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        super().__init__(f"{code}: {detail}" if detail else code)


class NativeCallFault(VideoError):
    """A foreign call raised instead of returning an ABI result; never retry it."""


def check(code: int, operation: str) -> None:
    if code != Result.OK:
        try:
            reason = Result(code).name
        except ValueError:
            reason = "UNKNOWN_RESULT"
        raise VideoError(f"{operation}_{reason}")


def bind(lib: Any) -> Any:
    if (c.sizeof(Open), c.sizeof(Status), c.sizeof(Completion)) != (72, 288, 152):
        raise VideoError("ABI_LAYOUT")
    try:
        for name, args in {
            "pv_abi_version": [],
            "pv_create": [c.POINTER(PTR)],
            "pv_submit_open": [PTR, c.POINTER(Open), c.POINTER(U64)],
            "pv_submit_open_progressive": [PTR, c.POINTER(Open), c.POINTER(U64)],
            "pv_submit_open_aligned": [
                PTR,
                c.POINTER(Open),
                c.POINTER(c.c_int32),
                U32,
                c.POINTER(U64),
            ],
            "pv_get_alignment_seed": [PTR, U32, c.POINTER(U64), c.POINTER(c.c_double)],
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
    except AttributeError:
        raise VideoError("ABI_EXPORT_MISSING") from None
    # Additive exports are optional until the new runtime is pinned. Bind
    # only when both are present; legacy runtimes retain the v1 contract.
    optional = {
        "pv_submit_open_fast_preview": [PTR, c.POINTER(Open), c.POINTER(U64)],
        "pv_get_status_with_preview": [PTR, c.POINTER(Status), c.POINTER(U32), c.POINTER(U64)],
    }
    if all(callable(getattr(lib, name, None)) for name in optional):
        for name, args in optional.items():
            fn = getattr(lib, name)
            fn.argtypes, fn.restype = args, U32
    local = {
        "pv_submit_open_local_proof": [PTR, c.POINTER(Open), c.POINTER(U64)],
        "pv_get_status_with_local_proof": [PTR, c.POINTER(Status), c.POINTER(U32), c.POINTER(U64)],
    }
    if all(callable(getattr(lib, name, None)) for name in local):
        for name, args in local.items():
            fn = getattr(lib, name)
            fn.argtypes, fn.restype = args, U32
    recovery = getattr(lib, "pv_get_recovery_counts", None)
    if callable(recovery):
        recovery.argtypes = [PTR, c.POINTER(U64), c.POINTER(U64), c.POINTER(U64)]
        recovery.restype = U32
    phone_open = getattr(lib, "pv_submit_open_phone_compare", None)
    if callable(phone_open):
        phone_open.argtypes, phone_open.restype = [PTR, c.POINTER(Open), c.POINTER(U64)], U32
    if lib.pv_abi_version() != 1:
        raise VideoError("ABI_VERSION")
    return lib
