"""Single-session host policy for the opt-in Viewer; independent of Qt."""
from __future__ import annotations

from time import perf_counter

from ._abi import Command, Mode, NativeCallFault, Outcome, State, VideoError
from .session import Request, Session, Snapshot

_OPERATIONAL = {State.READY, State.PAUSED, State.PLAYING, State.ENDED}


class Playback:
    """Serialize UI intents and wait for accepted SEEK position, not dispatch ACK.

    The GUI owns a Session on its own thread and keeps its HWND alive until
    drained. This controller never waits or uses a second playback clock.
    """

    def __init__(self, session: Session, *, prime_first_frame: bool = False) -> None:
        self.session = session
        self._prime_first_frame = prime_first_frame
        self.fast_preview = False
        self.priming = False
        self.first_frame_ms: float | None = None
        self.snapshot: Snapshot | None = None
        self.pending: Request | None = None
        self.seek_target: int | None = None
        self._seek_generation = 0
        self.error: str | None = None
        self.open_failed = False
        self.shutdown_error: str | None = None
        self.closing_started: float | None = None
        self._seek_started: float | None = None
        self._seek_kind = ""
        self.last_seek_ms: float | None = None
        self.last_seek_kind = ""
        self.faulted = False
        self.closing = False
        self._shutdown_requested = False
        self.destroyed = False
        # Observational host timings only; playback scheduling remains native.
        self._open_started = 0.0
        self._play_started: float | None = None
        self._play_present_baseline = 0
        self.open_ms: float | None = None
        self.first_present_ms: float | None = None

    @property
    def interactive(self) -> bool:
        s = self.snapshot
        return (
            not self.closing
            and not self.faulted
            and not self.priming
            and self.pending is None
            and self.seek_target is None
            and s is not None
            and s.state in _OPERATIONAL
            and s.expected_sets is not None
            and s.renderer_attached
        )

    def open(
        self,
        paths: tuple[str, ...],
        seconds: int,
        hwnd: int,
        frame_offsets: tuple[int, ...] | None = None,
        *,
        fast_preview: bool = False,
        phone_compare: bool = False,
        local_proof: bool = False,
    ) -> None:
        self._open_started = perf_counter()
        self.open_failed = True
        self.fast_preview = fast_preview
        try:
            if local_proof:
                self.pending = self.session.open(
                    paths,
                    seconds=seconds,
                    mode=Mode.RENDER,
                    cache_mib=128,
                    hwnd=hwnd,
                    phone_compare=phone_compare,
                    local_proof=True,
                )
            elif phone_compare:
                self.pending = self.session.open(
                    paths,
                    seconds=seconds,
                    mode=Mode.RENDER,
                    cache_mib=128,
                    hwnd=hwnd,
                    phone_compare=True,
                )
            elif fast_preview:
                self.pending = self.session.open(
                    paths,
                    seconds=seconds,
                    mode=Mode.RENDER,
                    cache_mib=128,
                    hwnd=hwnd,
                    frame_offsets=frame_offsets,
                    fast_preview=True,
                )
            elif frame_offsets is None:
                self.pending = self.session.open(
                    paths, seconds=seconds, mode=Mode.RENDER, cache_mib=128, hwnd=hwnd
                )
            else:
                self.pending = self.session.open(
                    paths,
                    seconds=seconds,
                    mode=Mode.RENDER,
                    cache_mib=128,
                    hwnd=hwnd,
                    frame_offsets=frame_offsets,
                )
            if self.pending is None:
                self._fail("OPEN_BUSY")
        except NativeCallFault as exc:
            self.quarantine(exc.code)
        except (VideoError, ValueError) as exc:
            self._fail(exc.code if isinstance(exc, VideoError) else "OPEN_ARGUMENT")

    def submit(self, command: Command, ordinal: int = 0) -> None:
        s = self.snapshot
        if not self.interactive or s is None:
            return
        if command not in (Command.PLAY, Command.PAUSE, Command.STOP, Command.SEEK):
            raise ValueError("unsupported viewer command")
        if command == Command.PLAY and s.state == State.PLAYING:
            return
        if command == Command.PAUSE and s.state != State.PLAYING:
            return
        if command == Command.SEEK and (
            s.expected_sets is None or not 0 <= ordinal < s.expected_sets
        ):
            return
        try:
            self.pending = self.session.submit(command, ordinal)
        except NativeCallFault as exc:
            self.quarantine(exc.code)
            return
        except (VideoError, ValueError) as exc:
            self._fail(exc.code if isinstance(exc, VideoError) else "COMMAND_ARGUMENT")
            return
        if self.pending is None:
            # No admission means no request debt. User can retry.
            return
        if command == Command.PLAY:
            self._play_started = perf_counter()
            self._play_present_baseline = s.play_presented
            self.first_present_ms = None
        elif command in (Command.PAUSE, Command.STOP, Command.SEEK):
            self._play_started = None
        if command == Command.SEEK:
            self.seek_target = ordinal
            self._seek_generation = s.generation
            self._seek_started = perf_counter()
            displayed = s.display_position
            direction = (
                "previous"
                if displayed is not None and ordinal == displayed - 1
                else "next"
                if displayed is not None and ordinal == displayed + 1
                else "jump"
            )
            verified = "indexed" if ordinal < s.indexed_sets else "unverified"
            self._seek_kind = f"{direction}, {verified}"

    def close(self) -> None:
        if self.destroyed or self._shutdown_requested or self.faulted:
            return
        if not self.closing:
            self.closing_started = perf_counter()
        self.closing = True
        self.priming = False
        self.seek_target = None
        self.snapshot = None
        try:
            self.session.request_shutdown()
        except NativeCallFault as exc:
            self.quarantine(exc.code)
            return
        except VideoError as exc:
            self.shutdown_error = exc.code
            return
        self.shutdown_error = None
        self._shutdown_requested = True

    def _fail(self, code: str) -> None:
        if self.error is None:
            self.error = code
        self.close()

    def quarantine(self, code: str) -> None:
        """Retain the handle/HWND but never enter an untrusted ABI again."""
        if self.faulted:
            return
        self.faulted = True
        self.priming = False
        self.error = code
        self.snapshot = None
        self.seek_target = None
        self.pending = None

    def tick(self) -> None:
        if self.destroyed or self.faulted:
            return
        try:
            self._tick_native()
        except VideoError as exc:
            # Failed poll, status or destroy cannot prove completion debt or
            # STOPPED. Do not keep polling or attempt unsafe handle release.
            self.quarantine(exc.code)
        except OSError:
            self.quarantine("NATIVE_CALL_TICK_FAULT")

    def _tick_native(self) -> None:
        opened_this_tick = False
        for result in self.session.poll():
            if result.request != self.pending:
                self.quarantine("VIEWER_COMPLETION_IDENTITY")
                return
            self.pending = None
            if not self.closing and result.outcome != Outcome.OK:
                self._fail(result.error or result.outcome.name)
                if self.faulted:
                    return
            elif not self.closing and result.request.command == Command.OPEN:
                self.open_failed = False
                self.open_ms = (perf_counter() - self._open_started) * 1000
                self.priming = self._prime_first_frame
                opened_this_tick = True
        if self.closing:
            if self._shutdown_requested and self.session.try_destroy():
                self.destroyed = True
                self.snapshot = None
            return
        s = self.session.snapshot()
        self.snapshot = s
        if self._play_started is not None and s.play_presented > self._play_present_baseline:
            self.first_present_ms = (perf_counter() - self._play_started) * 1000
            self._play_started = None
        if s.state in (State.FAULTED, State.STOPPED, State.SHUTTING_DOWN):
            self._fail(s.error or s.state.name)
            return
        if (
            self.pending is None
            and s.state in _OPERATIONAL
            and s.expected_sets is not None
            and not s.renderer_attached
        ):
            self._fail("RENDERER_NOT_ATTACHED")
            return
        if (
            self.seek_target is not None
            and self.pending is None
            and s.state == State.PAUSED
            and (
                s.position == self.seek_target and s.provisional_position is None
                if self.priming or not self.fast_preview
                else s.display_position == self.seek_target
            )
            and s.generation > self._seek_generation
        ):
            self.seek_target = None
            if self.priming:
                self.first_frame_ms = (perf_counter() - self._open_started) * 1000
                self.priming = False
            if self._seek_started is not None:
                self.last_seek_ms = (perf_counter() - self._seek_started) * 1000
                self.last_seek_kind = self._seek_kind
                if s.provisional_position is not None:
                    self.last_seek_kind += ", preview"
                elif s.locally_verified_position:
                    self.last_seek_kind += ", local proof"
                self._seek_started = None

        # OPEN only seeds the index and attaches the renderer. A single exact
        # native SEEK presents the seed before the Viewer enables interaction.
        # Give the Viewer the OPEN snapshot for aspect/geometry before dispatch.
        if (
            not opened_this_tick
            and self.priming
            and self.seek_target is None
            and self.pending is None
            and s.state == State.READY
            and s.expected_sets
            and s.renderer_attached
        ):
            try:
                self.pending = self.session.submit(Command.SEEK, 0)
            except NativeCallFault as exc:
                self.quarantine(exc.code)
                return
            except (VideoError, ValueError) as exc:
                self._fail(exc.code if isinstance(exc, VideoError) else "FIRST_FRAME_ARGUMENT")
                return
            if self.pending is None:
                self._fail("FIRST_FRAME_BUSY")
                return
            self.seek_target = 0
            self._seek_generation = s.generation
