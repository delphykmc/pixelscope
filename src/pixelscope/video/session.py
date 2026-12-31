"""Single-thread-owned asynchronous session; no Qt, frame transfer or waits."""

from __future__ import annotations

import ctypes as c
import itertools
import math
import ntpath
import re
import threading
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from . import _abi as a

_sessions = itertools.count(1)


@dataclass(frozen=True)
class Request:
    session: int
    epoch: int
    id: int
    command: a.Command


@dataclass(frozen=True)
class Completion:
    request: Request
    outcome: a.Outcome
    error: str | None


@dataclass(frozen=True)
class Snapshot:
    session: int
    epoch: int
    state: a.State
    renderer_attached: bool
    position: int | None
    target: int | None
    width: int
    height: int
    fps: float
    indexed_sets: int
    expected_sets: int | None
    generation: int
    accepted: int
    play_sets: int
    play_accepted: int
    play_presented: int
    play_dropped: int
    queue_peak_sets: int
    play_wall_s: float
    pending_commands: int
    pending_completions: int
    outstanding_commands: int
    active_request_id: int
    last_completed_id: int
    error: str | None
    container_sets: int | None = None
    alignment_starts: tuple[int, ...] = ()
    alignment_seed_pts: tuple[float, ...] = ()
    provisional_position: int | None = None
    locally_verified_position: bool = False
    locally_verified_sets: int = 0
    recovery_counts: tuple[int, int, int] | None = None

    @property
    def display_position(self) -> int | None:
        """Displayed ordinal; may be provisional, unlike position."""
        return self.provisional_position if self.provisional_position is not None else self.position


def _error(raw: bytes) -> str | None:
    # Native errors sometimes contain a source path. Only token-shaped or strictly
    # structured numeric diagnostics are exposed; arbitrary native text is never forwarded.
    if not raw:
        return None
    # Exact allowlist for the qualified bridge's fixed operation labels.
    # Never normalize arbitrary strings (which could include filenames).
    known = {
        b"metadata preflight rejected": "METADATA_PREFLIGHT_REJECTED",
        b"open input": "INPUT_OPEN_FAILED",
        b"stream info": "STREAM_INFO_FAILED",
        b"find video stream": "VIDEO_STREAM_NOT_FOUND",
        b"no decoder": "DECODER_NOT_FOUND",
        b"only H.264/HEVC supported": "UNSUPPORTED_CODEC",
        b"decoder lacks D3D11VA": "D3D11VA_DECODER_UNAVAILABLE",
        b"create D3D11VA device": "D3D11VA_DEVICE_FAILED",
        b"open decoder": "DECODER_OPEN_FAILED",
        b"hardware format not delivered": "HARDWARE_FORMAT_UNAVAILABLE",
        b"decoder receive failure": "DECODER_RECEIVE_FAILED",
        b"flush decoder": "DECODER_FLUSH_FAILED",
        b"read packet": "DECODER_READ_PACKET_FAILED",
        b"send packet": "DECODER_SEND_PACKET_FAILED",
        b"unexpected hardware frame": "UNEXPECTED_HARDWARE_FRAME",
        b"packet/frame allocation": "DECODER_PACKET_FRAME_ALLOCATION_FAILED",
        b"codec allocation": "DECODER_CODEC_ALLOCATION_FAILED",
        b"codec parameters": "DECODER_CODEC_PARAMETERS_FAILED",
        b"shared D3D11VA device reference": "D3D11VA_DEVICE_REFERENCE_FAILED",
        b"corrupt frame": "CORRUPT_FRAME",
        b"seek keyframe": "KEYFRAME_SEEK_FAILED",
        b"GPU completion timeout": "GPU_COMPLETION_TIMEOUT",
        b"nstream swap chain": "SWAP_CHAIN_CREATE_FAILED",
        b"nstream processor enumerator": "VIDEO_PROCESSOR_ENUMERATOR_FAILED",
        b"nstream video processor": "VIDEO_PROCESSOR_CREATE_FAILED",
        b"nstream processor input unsupported": "VIDEO_PROCESSOR_INPUT_UNSUPPORTED",
        b"nstream unsupported surface format": "VIDEO_SURFACE_FORMAT_UNSUPPORTED",
        b"nstream output view": "VIDEO_PROCESSOR_OUTPUT_VIEW_FAILED",
        b"nstream present": "DXGI_PRESENT_FAILED",
        b"nstream present not accepted": "DXGI_PRESENT_NOT_ACCEPTED",
        b"nstream processor blit": "VIDEO_PROCESSOR_BLIT_FAILED",
    }
    if raw in known:
        return known[raw]
    if re.fullmatch(rb"[A-Z][A-Z0-9_]{2,79}", raw):
        return raw.decode("ascii")

    # Keep share/identity diagnostics path-free; never forward unrestricted text.
    if raw.startswith(b"NAV_INDEX_SOURCE_LOCK "):
        lock = re.fullmatch(
            rb"NAV_INDEX_SOURCE_LOCK src=([1-4]) phase=(before|after) "
            rb"stage=(not_open|absolute|drive|open|file_type|identity_unavailable|"
            rb"identity_changed|metadata|metadata_changed) win32=([0-9]{1,10}) drive=([0-6])",
            raw,
        )
        if lock and int(lock[4]) <= 0xFFFFFFFF:
            return raw.decode("ascii")
        return "NAV_INDEX_SOURCE_LOCK CONTEXT_UNAVAILABLE"

    # V03d5 recovery errors add a fixed, numeric-only context to the token.
    # Parse the exact protocol instead of forwarding arbitrary native text.
    # The C ABI has 128 bytes including NUL: long details may be truncated.
    navigation_codes = (
        b"NAV_SEEK_WORK_LIMIT",
        b"NAV_SEEK_KEYFRAME_FAILED",
        b"NAV_EARLY_EOF",
        b"NAV_SEEK_REWIND",
        b"NAV_SEEK_OVERSHOT_OR_UNINDEXED",
        b"NAV_SEEK_DISCONTINUITY",
        b"NAV_INDEX_ORIGIN_DISCONTINUITY",
        b"NAV_SW_LUMA_MISMATCH",
        b"NAV_ORIGIN_REOPEN_FAILED",
        b"NAV_SEEK_DECODE_FAILED",
        b"NAV_ORIGIN_REOPEN_GPU_BUDGET",
        b"NAV_INDEX_SAMPLE_PTS_MISMATCH",
    )
    for code in navigation_codes:
        if not (raw.startswith(code + b" ") or raw.startswith(code + b":")):
            continue
        tail = raw[len(code) :]
        label = code.decode("ascii")
        if code in (b"NAV_ORIGIN_REOPEN_FAILED", b"NAV_SEEK_DECODE_FAILED") and tail.startswith(
            b":"
        ):
            cause, sep, context = tail[1:].partition(b" src=")
            # Exact fixed decoder operation names or the fixed native identity
            # check; never emit an exception's arbitrary message.
            detail = known.get(cause)
            if cause == b"NAV_ORIGIN_REOPEN_SOURCE_MISMATCH":
                detail = cause.decode("ascii")
            label += f": {detail or 'NATIVE_DETAIL_REDACTED'}"
            tail = sep + context if sep else b""
        elif tail.startswith(b":"):
            return label
        context = re.match(
            rb" src=([1-4]) target=([0-9]{1,5}) prev=(none|[0-9]{1,5}) attempt=([0-3]) ",
            tail,
        )
        extra = ""
        if (
            context
            and int(context[2]) < 18000
            and (context[3] == b"none" or int(context[3]) < 18000)
        ):
            extra = f" prev={context[3].decode('ascii')} attempt={int(context[4])}"
            tail = b" src=" + context[1] + b" target=" + context[2] + b" " + tail[context.end() :]
        fields = re.fullmatch(
            rb" src=([1-4]) target=([0-9]{1,5}) "
            rb"expected_pts=(none|-?[0-9]{1,19}) actual_pts=(none|-?[0-9]{1,19})",
            tail,
        )
        if fields and len(raw) < 127:
            # Reconstruct rather than returning raw bytes, with the same
            # bounded ordinal and int64 domain as the native producer.
            source, target, expected, actual = fields.groups()
            if int(target) < 18000 and all(
                -(2**63) <= int(v) < 2**63 for v in (expected, actual) if v != b"none"
            ):
                return (
                    f"{label} src={int(source)} target={int(target)}{extra} "
                    f"expected_pts={expected.decode('ascii')} actual_pts={actual.decode('ascii')}"
                )
        # No partial timestamps: a truncated number can be misleading.
        # The source and ordinal may still be complete, delimited fields.
        # Keep them if present, without exposing any remaining raw bytes.
        header = re.match(rb" src=([1-4]) target=([0-9]{1,5}) expected_pts=", tail)
        if len(raw) == 127 and header and int(header[2]) < 18000:
            return (
                f"{label} src={int(header[1])} target={int(header[2])}"
                f"{extra} PTS_CONTEXT_UNAVAILABLE"
            )
        return f"{label} CONTEXT_UNAVAILABLE"
    return "NATIVE_ERROR"


def _integer(value: object, low: int, high: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def alignment_starts(offsets: tuple[int, ...], count: int) -> tuple[int, ...]:
    if not (
        2 <= count <= 4
        and len(offsets) == count
        and all(_integer(x, -300, 300) for x in offsets)
        and offsets[0] == 0
        and max(offsets) - min(offsets) <= 300
    ):
        raise ValueError("Alignment requires reference 0 and a maximum span of 300 frames")
    return tuple(x - min(offsets) for x in offsets)


class NativeFaultLatch:
    """Shared by a runtime's sessions. Serialize short ABI calls across handles."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.code: str | None = None


class Session:
    """Created by Runtime. Keep a strong reference through try_destroy().

    Call on one host thread. A borrowed render HWND stays alive through
    successful CLOSE or STOPPED and destroy. No implicit shutdown/finalizer.
    """

    def __init__(self, lib: Any, fault_latch: NativeFaultLatch | None = None) -> None:
        self._lib = lib
        self._fault_latch = fault_latch if fault_latch is not None else NativeFaultLatch()
        self._owner = threading.current_thread()
        self._handle = a.PTR()
        a.check(self._call("CREATE", lib.pv_create, c.byref(self._handle)), "CREATE")
        if not self._handle:
            raise a.VideoError("CREATE_NULL_HANDLE")
        self._session = next(_sessions)
        self._epoch = 0
        self._pending: dict[int, Request] = {}
        self._last_id = 0
        self._closing = False
        self._destroyed = False
        self._opened = False
        self._expected: int | None = None
        self._container: int | None = None
        self._full_clip = False
        self._phone_compare = False
        self._fast_preview = False
        self._local_proof = False
        self._aligned_offsets: tuple[int, ...] | None = None
        self._alignment_starts: tuple[int, ...] = ()
        self._alignment_seed_pts: tuple[float, ...] = ()
        self._seek: tuple[Request, int, int] | None = None
        self._seek_done = False

    def _call(self, operation: str, fn: Any, *args: Any) -> int:
        latch = self._fault_latch
        with latch.lock:
            if latch.code is not None:
                raise a.NativeCallFault(latch.code)
            try:
                return int(fn(*args))
            except Exception:
                # ctypes maps a Windows access violation to OSError. Never
                # forward raw pointer text or trust this runtime afterward.
                latch.code = f"NATIVE_CALL_{operation}_FAULT"
                raise a.NativeCallFault(latch.code) from None

    def _guard(self, *, destroyed_ok: bool = False) -> None:
        if threading.current_thread() is not self._owner:
            raise a.VideoError("SESSION_WRONG_THREAD")
        if self._fault_latch.code is not None:
            raise a.NativeCallFault(self._fault_latch.code)
        if self._destroyed and not destroyed_ok:
            raise a.VideoError("SESSION_DESTROYED")

    def _admit(self, command: a.Command, epoch: int, fn: Any, *args: Any) -> Request | None:
        self._guard()
        if self._closing:
            raise a.VideoError("SESSION_SHUTTING_DOWN")
        if len(self._pending) >= 16:
            return None
        output = a.U64()
        code = self._call("SUBMIT", fn, self._handle, *args, c.byref(output))
        if code == a.Result.BUSY:
            return None
        a.check(code, "SUBMIT")
        if output.value <= self._last_id:
            raise a.VideoError("ABI_REQUEST_ID")
        self._last_id = output.value
        request = Request(self._session, epoch, output.value, command)
        self._pending[request.id] = request
        return request

    def open(
        self,
        paths: Iterable[str],
        *,
        seconds: int,
        mode: a.Mode = a.Mode.SW,
        cache_mib: int = 0,
        preview: bool = False,
        hwnd: int = 0,
        frame_offsets: tuple[int, ...] | None = None,
        fast_preview: bool = False,
        phone_compare: bool = False,
        local_proof: bool = False,
    ) -> Request | None:
        """Submit progressive OPEN. None means backpressure, not accepted."""
        self._guard()
        if self._closing:
            raise a.VideoError("SESSION_SHUTTING_DOWN")
        if self._pending or self.snapshot().state != a.State.CLOSED:
            raise a.VideoError("OPEN_REQUIRES_CLOSED_DRAINED")
        if isinstance(paths, str | bytes):
            raise ValueError("paths must be a sequence of absolute Windows paths")
        path_tuple = tuple(paths)
        if not 1 <= len(path_tuple) <= 4 or any(
            not isinstance(p, str)
            or "\0" in p
            or not ntpath.splitdrive(p)[0]
            or not ntpath.isabs(p)
            or len(p.encode("utf-16-le", errors="surrogatepass")) >= 65536
            for p in path_tuple
        ):
            raise ValueError("expected 1–4 absolute Windows paths")
        mode = a.Mode(mode)
        if not (
            _integer(seconds, 0, 600)
            and (seconds != 0 or len(path_tuple) == 1 or phone_compare)
            and _integer(cache_mib, 0, 128)
            and _integer(hwnd, 0, 2**64 - 1)
            and isinstance(preview, bool)
            and isinstance(fast_preview, bool)
            and isinstance(phone_compare, bool)
            and isinstance(local_proof, bool)
            and (bool(hwnd) == (mode == a.Mode.RENDER))
        ):
            raise ValueError("invalid OPEN options")
        if local_proof:
            if (
                fast_preview
                or frame_offsets is not None
                or (not phone_compare and (seconds != 0 or len(path_tuple) != 1))
            ):
                raise ValueError("Local proof requires a single Full clip or Phone comparison")
            if not all(
                callable(getattr(self._lib, name, None))
                for name in ("pv_submit_open_local_proof", "pv_get_status_with_local_proof")
            ):
                raise a.VideoError("LOCAL_PROOF_RUNTIME_UNAVAILABLE")
        if phone_compare:
            if len(path_tuple) < 2 or frame_offsets is not None or fast_preview:
                raise ValueError("Phone comparison requires 2–4 sources without manual alignment")
            if not local_proof and not callable(
                getattr(self._lib, "pv_submit_open_phone_compare", None)
            ):
                raise a.VideoError("PHONE_COMPARISON_RUNTIME_UNAVAILABLE")
        if fast_preview:
            if seconds != 0 or len(path_tuple) != 1 or frame_offsets is not None:
                raise ValueError("Fast preview requires a single full clip")
            if not all(
                callable(getattr(self._lib, name, None))
                for name in ("pv_submit_open_fast_preview", "pv_get_status_with_preview")
            ):
                raise a.VideoError("FAST_PREVIEW_RUNTIME_UNAVAILABLE")
        if frame_offsets is not None:
            frame_offsets = tuple(frame_offsets)
            if seconds == 0:
                raise ValueError("Alignment requires a positive Range")
            alignment_starts(frame_offsets, len(path_tuple))
        opts = a.abi(a.Open)
        opts.mode, opts.stream_count = mode, len(path_tuple)
        opts.index_seconds, opts.cache_mib = seconds, cache_mib
        opts.preview, opts.hwnd = preview, hwnd
        for index, path in enumerate(path_tuple):
            opts.paths[index] = path
        if frame_offsets is None:
            submit_open = (
                self._lib.pv_submit_open_local_proof
                if local_proof
                else self._lib.pv_submit_open_phone_compare
                if phone_compare
                else self._lib.pv_submit_open_fast_preview
                if fast_preview
                else self._lib.pv_submit_open_progressive
            )
            request = self._admit(a.Command.OPEN, self._epoch + 1, submit_open, c.byref(opts))
        else:
            offsets = (c.c_int32 * len(frame_offsets))(*frame_offsets)
            request = self._admit(
                a.Command.OPEN,
                self._epoch + 1,
                self._lib.pv_submit_open_aligned,
                c.byref(opts),
                offsets,
                len(frame_offsets),
            )
        if request:
            self._epoch += 1
            self._opened = False
            self._expected = None
            self._container = None
            self._full_clip = seconds == 0 and not phone_compare
            self._phone_compare = phone_compare
            self._fast_preview = fast_preview
            self._local_proof = local_proof
            self._aligned_offsets = frame_offsets
            self._alignment_starts = ()
            self._alignment_seed_pts = ()
            self._seek = None
        return request

    def submit(self, command: a.Command, ordinal: int = 0) -> Request | None:
        self._guard()
        command = a.Command(command)
        if command == a.Command.OPEN:
            raise ValueError("use open()")
        if not _integer(ordinal, 0, 2**64 - 1) or (command != a.Command.SEEK and ordinal):
            raise ValueError("invalid ordinal")
        if command == a.Command.SEEK and self._expected is not None and ordinal >= self._expected:
            raise ValueError("ordinal outside requested prefix")
        if self._closing:
            raise a.VideoError("SESSION_SHUTTING_DOWN")
        previous_generation = 0
        if command != a.Command.CLOSE:
            if not self._opened or any(
                r.command in (a.Command.OPEN, a.Command.CLOSE) for r in self._pending.values()
            ):
                raise a.VideoError("COMMAND_REQUIRES_OPEN")
            status = self.snapshot()
            previous_generation = status.generation
            if status.state in (a.State.FAULTED, a.State.STOPPED, a.State.SHUTTING_DOWN):
                raise a.VideoError("COMMAND_REQUIRES_OPERATIONAL")
            if self._expected is None:
                raise a.VideoError("OPEN_NOT_SETTLED")
            if command == a.Command.SEEK and ordinal >= self._expected:
                raise ValueError("ordinal outside requested prefix")
            if command == a.Command.PLAY and self._seek is not None:
                _, seek_ordinal, previous_generation = self._seek
                if not (
                    self._seek_done
                    and not self._pending
                    and status.state == a.State.PAUSED
                    and status.display_position == seek_ordinal
                    and status.generation > previous_generation
                ):
                    raise a.VideoError("PLAY_REQUIRES_ACCEPTED_SEEK")
        request = self._admit(command, self._epoch, self._lib.pv_submit, command, ordinal)
        if request and command == a.Command.SEEK:
            self._seek = (request, ordinal, previous_generation)
            self._seek_done = False
        if request and command == a.Command.PLAY:
            self._seek = None
        return request

    def poll(self, limit: int = 16) -> tuple[Completion, ...]:
        """Return at most limit completions, in native completion order."""
        self._guard()
        if not _integer(limit, 1, 16):
            raise ValueError("limit must be 1–16")
        result = []
        for _ in range(limit):
            raw = a.abi(a.Completion)
            code = self._call("POLL", self._lib.pv_poll_completion, self._handle, c.byref(raw))
            if code == a.Result.EMPTY:
                break
            a.check(code, "POLL")
            request = self._pending.get(raw.request_id)
            if (
                (raw.struct_size, raw.abi_version) != (152, 1)
                or not request
                or raw.command != request.command
            ):
                raise a.VideoError("ABI_COMPLETION_IDENTITY")
            try:
                outcome = a.Outcome(raw.outcome)
            except ValueError:
                raise a.VideoError("ABI_COMPLETION_OUTCOME") from None
            del self._pending[request.id]
            if request.command == a.Command.OPEN:
                self._opened = outcome == a.Outcome.OK
            elif request.command == a.Command.CLOSE and outcome == a.Outcome.OK:
                self._opened, self._expected = False, None
                self._container = None
                self._full_clip = False
                self._phone_compare = False
                self._fast_preview = False
                self._local_proof = False
                self._aligned_offsets = None
                self._alignment_starts = ()
                self._alignment_seed_pts = ()
                self._seek = None
            elif self._seek is not None:
                if request == self._seek[0]:
                    self._seek_done = outcome == a.Outcome.OK
                elif (
                    request.command == a.Command.STOP
                    and outcome == a.Outcome.OK
                    and request.id > self._seek[0].id
                ):
                    self._seek = None
            result.append(Completion(request, outcome, _error(raw.error)))
        return tuple(result)

    def snapshot(self) -> Snapshot:
        self._guard()
        s = a.abi(a.Status)
        has_preview, preview_ordinal = a.U32(), a.U64()
        has_local, local_sets = a.U32(), a.U64()
        if self._local_proof:
            a.check(
                self._call(
                    "STATUS_LOCAL",
                    self._lib.pv_get_status_with_local_proof,
                    self._handle,
                    c.byref(s),
                    c.byref(has_local),
                    c.byref(local_sets),
                ),
                "STATUS_LOCAL",
            )
        elif self._fast_preview:
            a.check(
                self._call(
                    "STATUS_PREVIEW",
                    self._lib.pv_get_status_with_preview,
                    self._handle,
                    c.byref(s),
                    c.byref(has_preview),
                    c.byref(preview_ordinal),
                ),
                "STATUS_PREVIEW",
            )
        else:
            a.check(
                self._call("STATUS", self._lib.pv_get_status, self._handle, c.byref(s)), "STATUS"
            )
        if has_preview.value not in (0, 1) or (not has_preview.value and preview_ordinal.value):
            raise a.VideoError("ABI_PROVISIONAL_POSITION")
        if (s.struct_size, s.abi_version) != (288, 1):
            raise a.VideoError("ABI_STATUS_LAYOUT")
        try:
            state = a.State(s.state)
        except ValueError:
            raise a.VideoError("ABI_STATUS_STATE") from None
        # Query separately only after settled successful OPEN, before any
        # other command. Expected count is immutable for that open epoch.
        if (
            self._opened
            and self._expected is None
            and not self._pending
            and state in (a.State.READY, a.State.PAUSED, a.State.ENDED)
        ):
            out = a.U64()
            a.check(
                self._call("EXPECTED", self._lib.pv_get_expected_sets, self._handle, c.byref(out)),
                "EXPECTED",
            )
            if not 1 <= out.value <= 18000:
                raise a.VideoError("ABI_EXPECTED_COUNT")
            if self._full_clip:
                bound = a.U64()
                a.check(
                    self._call(
                        "CONTAINER", self._lib.pv_get_container_sets, self._handle, c.byref(bound)
                    ),
                    "CONTAINER",
                )
                if not (
                    out.value <= bound.value <= 18000
                    and bound.value - out.value <= 2
                    and 1 <= s.indexed_sets <= out.value
                ):
                    raise a.VideoError("ABI_FULL_CLIP_COUNT")
                self._container = bound.value
            if self._aligned_offsets is not None:
                starts, times = [], []
                for i, want in enumerate(
                    alignment_starts(self._aligned_offsets, len(self._aligned_offsets))
                ):
                    first, pts = a.U64(), c.c_double()
                    a.check(
                        self._call(
                            "ALIGNMENT",
                            self._lib.pv_get_alignment_seed,
                            self._handle,
                            i,
                            c.byref(first),
                            c.byref(pts),
                        ),
                        "ALIGNMENT",
                    )
                    if first.value != want or not math.isfinite(pts.value):
                        raise a.VideoError("ABI_ALIGNMENT_SEED")
                    starts.append(first.value)
                    times.append(pts.value)
                self._alignment_starts = tuple(starts)
                self._alignment_seed_pts = tuple(times)
            self._expected = out.value
        expected = (
            self._expected
            if state
            not in (
                a.State.CLOSED,
                a.State.CLOSING,
                a.State.STOPPED,
                a.State.SHUTTING_DOWN,
            )
            else None
        )
        # Full-clip bounds can be predicted from the edit-aware demux index.
        # Native publishes the last verified row only after decoder EOF.
        if (
            (self._full_clip or self._phone_compare or self._aligned_offsets is not None)
            and expected is not None
            and state
            in (
                a.State.READY,
                a.State.SEEKING,
                a.State.PLAYING,
                a.State.PAUSED,
                a.State.ENDED,
            )
            and not (
                1 <= s.indexed_sets <= expected
                and (
                    state != a.State.ENDED
                    or s.indexed_sets == expected
                    or (self._local_proof and has_local.value == 1 and s.position == expected - 1)
                )
                and (
                    not s.has_position
                    or s.position < s.indexed_sets
                    or (self._local_proof and has_local.value == 1 and s.position < expected)
                )
            )
        ):
            raise a.VideoError(
                "ABI_PHONE_COUNT"
                if self._phone_compare
                else "ABI_FULL_CLIP_COUNT"
                if self._full_clip
                else "ABI_ALIGNED_COUNT"
            )
        local_position_valid = (
            self._local_proof
            and expected is not None
            and s.has_position
            and s.indexed_sets <= s.position < expected
            and local_sets.value
            and state
            in (a.State.SEEKING, a.State.PAUSED, a.State.PLAYING, a.State.ENDED, a.State.FAULTED)
        )
        if (
            has_local.value not in (0, 1)
            or (has_local.value and not local_position_valid)
            or local_sets.value > (expected or 18000)
        ):
            raise a.VideoError("ABI_LOCAL_PROOF_POSITION")
        if has_preview.value and (
            not self._fast_preview
            or expected is None
            or preview_ordinal.value >= expected
            or state not in (a.State.SEEKING, a.State.PAUSED, a.State.PLAYING, a.State.FAULTED)
        ):
            raise a.VideoError("ABI_PROVISIONAL_POSITION")
        counts = None
        recovery = getattr(self._lib, "pv_get_recovery_counts", None)
        if callable(recovery):
            gap, reopen, seal = a.U64(), a.U64(), a.U64()
            a.check(
                self._call(
                    "RECOVERY_COUNTS",
                    recovery,
                    self._handle,
                    c.byref(gap),
                    c.byref(reopen),
                    c.byref(seal),
                ),
                "RECOVERY_COUNTS",
            )
            counts = (gap.value, reopen.value, seal.value)
        return Snapshot(
            self._session,
            self._epoch,
            state,
            bool(s.renderer_attached),
            s.position if s.has_position else None,
            s.target if s.has_target else None,
            s.width,
            s.height,
            s.fps,
            s.indexed_sets,
            expected,
            s.generation,
            s.accepted,
            s.play_sets,
            s.play_accepted,
            s.play_presented,
            s.play_dropped,
            s.queue_peak_sets,
            s.play_wall_s,
            s.pending_commands,
            s.pending_completions,
            s.outstanding_commands,
            s.active_request_id,
            s.last_completed_id,
            _error(s.error),
            self._container if expected is not None else None,
            self._alignment_starts if expected is not None else (),
            self._alignment_seed_pts if expected is not None else (),
            preview_ordinal.value if has_preview.value else None,
            bool(has_local.value),
            local_sets.value,
            counts,
        )

    def request_shutdown(self) -> None:
        self._guard()
        if not self._closing:
            a.check(self._call("SHUTDOWN", self._lib.pv_request_shutdown, self._handle), "SHUTDOWN")
            self._closing = True

    def try_destroy(self) -> bool:
        """Nonblocking; caller must drain all completions first."""
        self._guard(destroyed_ok=True)
        if self._destroyed:
            return True
        if self._pending:
            return False
        s = self.snapshot()
        if s.state != a.State.STOPPED or s.outstanding_commands:
            return False
        code = self._call("DESTROY", self._lib.pv_destroy, self._handle)
        if code == a.Result.BUSY:
            return False
        a.check(code, "DESTROY")
        self._handle = a.PTR()
        self._destroyed = True
        return True
