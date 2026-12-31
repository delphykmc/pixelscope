"""Explicit, independently pinned Windows native runtime. No import-time load."""

from __future__ import annotations

import ctypes as c
import hashlib
import os
import re
import shutil
import stat
import struct
import threading
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Protocol, cast

from ._abi import VideoError, bind
from .session import NativeFaultLatch, Session

BRIDGE_NAME = "pixelscope_video_bridge.dll"
# V03d5 network identity candidate; Windows CI passed, owner NAS/GPU pending.
BRIDGE_SOURCE_COMMIT = "ebb05e0a299e870afada66d72864aa876b29456e"
BRIDGE_ARTIFACT_COMMIT = "d119701fc839ef71c10ce2921a481c3e75559838"
BRIDGE_ARTIFACT_PATH = f"phone-candidates/{BRIDGE_SOURCE_COMMIT}/{BRIDGE_NAME}"
BRIDGE_SHA256 = "86af1031cdbdb11c8a5af96170e3de63a93bdfa5ed530a1c2f30ba0e16cf973f"
# Diagnostic hints only: never use this table to accept an unpinned DLL.
# Full hashes identify known candidates; prefixes are for display only.
_BRIDGE_CHECKOUT_HINTS = {
    "86af1031cdbdb11c8a5af96170e3de63a93bdfa5ed530a1c2f30ba0e16cf973f": (
        "video/v03d5-local-proof-integration (network source identity pin)"
    ),
    "fb3bdfec3ddd172be4d18e706fbad8aa3021116d2a3f5857c45ca727b80b9340": (
        "video/v03d5-local-proof-integration (cross-review recovery diagnostics pin)"
    ),
    "64d0dfacef3e9b1f1173a92a0d1997b3b9ec2a4648e9d6aa331bec47d7383d67": (
        "video/v03d5-local-proof-integration (indexed-read/origin-seal pin)"
    ),
    "95c2213001a07a92219ca9fa29b2128322396a32804fc402194395289cb51686": (
        "video/v03d5-local-proof-integration (V03d5 seek recovery native pin)"
    ),
    "0c3befde76904974cd1da6673abf8513af87f850f308f66aa3b36163dbe33ac0": (
        "video/v03d5-local-proof-integration before seek recovery (V03d5 initial pin)"
    ),
    "abff58065e41cb3c5c998fa907212df86b9dc4727235462671a22506f376be41": (
        "video/v03d1-phone-compare (V03d1 native pin)"
    ),
    "579e7bf87d58e2581ca36fee2eded1703816bdf4ae224cade62dd85d78bd2a03": (
        "video/v03c4j-integrated-owner (V03c4i native pin)"
    ),
    "ece410ffcfd7b15d13f77cff6d1b0750bdbdb0547710141ed440d04a88f958d7": (
        "video/v03b2-viewer-alignment, video/v03b3-viewer-open-ux, "
        "video/v03b4-runtime-reuse (V03b2 pin)"
    ),
    "c2e01708f88ac12750c5f537454665b5c71bfe82e57e1ede746355da42fc086c": (
        "video/v03c2-viewer-idle-index, video/v03c3-runtime-startup (V03c2 pin)"
    ),
}
SDK_SHA256 = "3e47bda1607740550141e37c0e49d1e5182b34699f15adfd137ee266d346811a"
# Exact DLL inventory from SDK_SHA256, verified against the locked ZIP in CI.
# Runtime loading verifies the installed bytes directly, without opening the ZIP.
SDK_DLL_SHA256 = {
    "avcodec-62.dll": "4f817870cfaeaced3e34a083c50a1b4be0389202d7fb821632d47cf9b3f4d82a",
    "avdevice-62.dll": "34bc695cfdd3106de29551c6868f1c2cdc0fa36903494506f1708251e6a3075e",
    "avfilter-11.dll": "28e202431dc0643af97c307dc6437da13f8c08aa016fc28d1f9ec8fd0336e172",
    "avformat-62.dll": "bcf514a394dc5ec43fe64e4f1624ba63b23e9c25967081ea2d03d95b0dc359ef",
    "avutil-60.dll": "481620c7b5cd8e831a50762fae55699c821091e96c42226d04fee725a4aae2f5",
    "swresample-6.dll": "3baad8ac0c8f0050cfd5742f5104603a27127397521409bf7d1742e6d02f955b",
    "swscale-9.dll": "d217a08bcd92b3a4b7ecb02e841724460a5c94a103d957370cfe75e892ac3dc2",
}
_LOCK = threading.Lock()
_RUNTIME: Runtime | None = None
_IDENTITY: _RuntimeIdentity | None = None
_PINNED_LIBRARY: Any = None
_LOAD_FAILED = False
_FLAGS = 0x100 | 0x800  # LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | SYSTEM32


class _Readable(Protocol):
    def read(self, size: int, /) -> bytes:
        ...


def _digest(stream: _Readable) -> str:
    sha = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        sha.update(block)
    return sha.hexdigest()


def _bridge_hash_error(code: str, actual: str) -> VideoError:
    expected_checkout = _BRIDGE_CHECKOUT_HINTS.get(BRIDGE_SHA256, "current app checkout")
    actual_checkout = _BRIDGE_CHECKOUT_HINTS.get(actual, "unrecognized candidate")
    return VideoError(
        code,
        f"{BRIDGE_NAME}: expected SHA256={BRIDGE_SHA256[:8]}, actual={actual[:8]}; "
        f"expected native source={BRIDGE_SOURCE_COMMIT[:8]}, "
        f"artifact={BRIDGE_ARTIFACT_COMMIT[:8]}; "
        f"expected pin: {expected_checkout}; supplied DLL pin: {actual_checkout}. "
        "Use the artifact pinned by the imported app runtime, not the artifact branch tip.",
    )


def _local_path(path: str | Path, *, directory: bool = False) -> Path:
    path = Path(path)
    if not path.is_absolute():
        raise VideoError("RUNTIME_ABSOLUTE_PATH_REQUIRED")
    # Check every component before resolving, including junctions.
    if ".." in path.parts:
        raise VideoError("RUNTIME_PATH_TRAVERSAL")
    if os.name == "nt":
        if not re.fullmatch(r"[A-Za-z]:\\", path.anchor):
            raise VideoError("RUNTIME_LOCAL_PATH_REQUIRED")
        kernel = cast(Any, c).WinDLL("kernel32", use_last_error=True)
        kernel.GetDriveTypeW.argtypes = [c.c_wchar_p]
        kernel.GetDriveTypeW.restype = c.c_uint32
        if kernel.GetDriveTypeW(path.anchor) not in (2, 3):
            raise VideoError("RUNTIME_LOCAL_PATH_REQUIRED")
    try:
        for part in (*reversed(path.parents), path):
            info = part.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise VideoError("RUNTIME_REPARSE_POINT")
        if not (path.is_dir() if directory else path.is_file()):
            raise VideoError("RUNTIME_PATH_TYPE")
        return path.resolve(strict=True)
    except OSError:
        raise VideoError("RUNTIME_PATH_MISSING_OR_INACCESSIBLE") from None


def _check_platform() -> None:
    if os.name != "nt":
        raise VideoError("RUNTIME_WINDOWS_REQUIRED")
    if c.sizeof(c.c_void_p) != 8:
        raise VideoError("RUNTIME_AMD64_REQUIRED")
    kernel = cast(Any, c).WinDLL("kernel32", use_last_error=True)
    try:
        query = kernel.IsWow64Process2
    except AttributeError:
        raise VideoError("RUNTIME_ARCH_QUERY_UNAVAILABLE") from None
    kernel.GetCurrentProcess.restype = c.c_void_p
    query.argtypes = [c.c_void_p, c.POINTER(c.c_uint16), c.POINTER(c.c_uint16)]
    query.restype = c.c_int
    machine, native = c.c_uint16(), c.c_uint16()
    if not query(kernel.GetCurrentProcess(), c.byref(machine), c.byref(native)):
        raise VideoError("RUNTIME_ARCH_QUERY_FAILED")
    if (machine.value or native.value) != 0x8664:
        raise VideoError("RUNTIME_AMD64_REQUIRED")


def _check_pe(path: Path) -> None:
    try:
        with path.open("rb") as stream:
            if stream.read(2) != b"MZ":
                raise ValueError
            stream.seek(60)
            (offset,) = struct.unpack("<I", stream.read(4))
            stream.seek(offset)
            if stream.read(6) != b"PE\0\0\x64\x86":
                raise ValueError
    except (OSError, ValueError, struct.error):
        raise VideoError("RUNTIME_DLL_NOT_AMD64") from None


@contextmanager
def _sdk(archive: str | Path) -> Iterator[tuple[zipfile.ZipFile, dict[str, zipfile.ZipInfo]]]:
    """Read inventory only from the exact pinned archive; no extractall()."""
    archive = _local_path(archive)
    try:
        with archive.open("rb") as stream:
            actual = _digest(stream)
            if actual != SDK_SHA256:
                raise VideoError(
                    "SDK_HASH_MISMATCH", f"expected SHA256={SDK_SHA256[:8]}, actual={actual[:8]}"
                )
            stream.seek(0)
            with zipfile.ZipFile(stream) as package:
                dlls = {}
                for info in package.infolist():
                    name = PurePosixPath(info.filename)
                    if name.suffix.lower() != ".dll":
                        continue
                    if (
                        name.is_absolute()
                        or ".." in name.parts
                        or "\\" in info.filename
                        or len(name.parts) not in (2, 3)
                        or name.parent.name != "bin"
                        or not re.fullmatch(r"[a-zA-Z0-9_.-]+\.dll", name.name, re.I)
                        or stat.S_ISLNK(info.external_attr >> 16)
                    ):
                        raise VideoError("SDK_DLL_INVENTORY")
                    key = name.name.lower()
                    if key == BRIDGE_NAME or key in dlls:
                        raise VideoError("SDK_DLL_INVENTORY")
                    dlls[key] = info
                if not dlls or not all(
                    any(k.startswith(prefix) for k in dlls)
                    for prefix in ("avcodec-", "avformat-", "avutil-", "swscale-", "swresample-")
                ):
                    raise VideoError("SDK_DLL_INVENTORY")
                yield package, dlls
    except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
        if isinstance(exc, VideoError):
            raise
        raise VideoError("SDK_READ_FAILED") from None


def _dll_paths(directory: Path, expected: set[str]) -> dict[str, Path]:
    paths = {}
    try:
        for item in directory.iterdir():
            if item.suffix.lower() == ".dll":
                key = item.name.lower()
                if key not in expected or key in paths:
                    raise VideoError("RUNTIME_DLL_INVENTORY")
                paths[key] = _local_path(item)
        if set(paths) != expected:
            raise VideoError("RUNTIME_DLL_INVENTORY")
    except OSError:
        raise VideoError("RUNTIME_DLL_READ_FAILED") from None
    return paths


def verify_sdk_manifest(archive: str | Path) -> None:
    """CI/release check: prove the source-pinned inventory matches the locked ZIP."""
    with _sdk(archive) as (package, dlls):
        actual = {}
        for name, info in dlls.items():
            with package.open(info) as stream:
                actual[name] = _digest(stream)
    if actual != SDK_DLL_SHA256:
        missing = sorted(SDK_DLL_SHA256.keys() - actual.keys())
        extra = sorted(actual.keys() - SDK_DLL_SHA256.keys())
        changed = [
            f"{name}: expected={SDK_DLL_SHA256[name][:8]}, actual={actual[name][:8]}"
            for name in sorted(actual.keys() & SDK_DLL_SHA256.keys())
            if actual[name] != SDK_DLL_SHA256[name]
        ]
        raise VideoError(
            "SDK_DLL_PIN_MISMATCH", f"missing={missing}; extra={extra}; changed={changed}"
        )


def _verified_files(directory: str | Path) -> dict[str, Path]:
    directory = _local_path(directory, directory=True)
    expected = {**SDK_DLL_SHA256, BRIDGE_NAME: BRIDGE_SHA256}
    paths = _dll_paths(directory, set(expected))
    try:
        for key, path in paths.items():
            with path.open("rb") as stream:
                actual = _digest(stream)
                if actual != expected[key]:
                    if key == BRIDGE_NAME:
                        raise _bridge_hash_error("RUNTIME_DLL_HASH_MISMATCH", actual)
                    raise VideoError(
                        "RUNTIME_DLL_HASH_MISMATCH",
                        f"{key}: expected SHA256={expected[key][:8]}, actual={actual[:8]}",
                    )
            _check_pe(path)
    except OSError:
        raise VideoError("RUNTIME_DLL_READ_FAILED") from None
    return paths


@dataclass(frozen=True)
class _RuntimeIdentity:
    archive: Path
    paths: tuple[tuple[str, Path], ...]
    stamps: tuple[tuple[int, int, int, int, int], ...]


def _runtime_identity(archive: Path, paths: dict[str, Path]) -> _RuntimeIdentity:
    ordered = tuple(sorted(paths.items()))
    try:
        infos = [path.stat() for path in (archive, *(path for _, path in ordered))]
    except OSError:
        raise VideoError("RUNTIME_FILE_STAT_FAILED") from None
    stamps = tuple(
        (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        for info in infos
    )
    return _RuntimeIdentity(archive, ordered, stamps)


def _loaded_modules() -> list[Path]:
    """Enumerate actual module paths, not GetModuleHandle's basename guess."""
    kernel = cast(Any, c).WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = c.c_void_p
    process = kernel.GetCurrentProcess()
    enum = kernel.K32EnumProcessModules
    enum.argtypes = [c.c_void_p, c.POINTER(c.c_void_p), c.c_uint32, c.POINTER(c.c_uint32)]
    enum.restype = c.c_int
    filename = kernel.K32GetModuleFileNameExW
    filename.argtypes = [c.c_void_p, c.c_void_p, c.c_wchar_p, c.c_uint32]
    filename.restype = c.c_uint32
    for size in (256, 1024, 4096, 16384):
        modules = (c.c_void_p * size)()
        needed = c.c_uint32()
        if not enum(process, modules, c.sizeof(modules), c.byref(needed)):
            raise VideoError("RUNTIME_MODULE_ENUM_FAILED")
        if needed.value <= c.sizeof(modules):
            break
    else:
        raise VideoError("RUNTIME_MODULE_ENUM_FAILED")
    paths = []
    for module in modules[: needed.value // c.sizeof(c.c_void_p)]:
        buffer = c.create_unicode_buffer(32768)
        count = filename(process, module, buffer, len(buffer))
        if not count or count >= len(buffer) - 1:
            raise VideoError("RUNTIME_MODULE_PATH_FAILED")
        paths.append(Path(buffer.value))
    return paths


def _check_collisions(
    paths: dict[str, Path], *, require_bridge: bool = False, reject_preloaded: bool = False
) -> None:
    bridge_seen = False
    for module in _loaded_modules():
        name = module.name.lower()
        if name in paths:
            if reject_preloaded:
                raise VideoError("RUNTIME_DLL_PRELOADED")
            if os.path.normcase(str(module)) != os.path.normcase(str(paths[name])):
                raise VideoError("RUNTIME_DLL_COLLISION")
            bridge_seen |= name == BRIDGE_NAME
    if require_bridge and not bridge_seen:
        raise VideoError("RUNTIME_BRIDGE_NOT_LOADED")


class Runtime:
    """One pinned process-lifetime DLL identity; creates independent handles."""

    def __init__(self, lib: Any, directory: Path) -> None:
        self._lib = lib
        self._directory = directory
        self._fault_latch = NativeFaultLatch()

    @property
    def directory(self) -> Path:
        return self._directory

    def create_session(self) -> Session:
        return Session(self._lib, self._fault_latch)


def load_runtime(runtime_dir: str | Path, archive: str | Path) -> Runtime:
    """Explicit blocking integrity/load operation; call off a future GUI thread.

    The caller must supply a trusted local directory not writable by other
    actors during verification/load/use. This is not an adversarial-directory
    sandbox. No DLL unload or alternate runtime identity within this process.
    The staged DLL inventory, full hashes and PE checks are verified before
    first load against source pins. ZIP content is checked at staging,
    CI manifest verification and rejection diagnostics, not here. The
    archive path and metadata remain part of the process identity.
    Later calls check paths, inventory, file metadata and loaded modules. Metadata
    is a change detector for the trusted immutable runtime, not authentication.
    """
    global _RUNTIME, _IDENTITY, _PINNED_LIBRARY, _LOAD_FAILED
    _check_platform()
    with _LOCK:
        if _LOAD_FAILED:
            raise VideoError("RUNTIME_RESTART_REQUIRED")
        directory = _local_path(runtime_dir, directory=True)
        archive_path = _local_path(archive)
        if _RUNTIME is not None:
            if _IDENTITY is None:
                raise VideoError("RUNTIME_RESTART_REQUIRED")
            if _RUNTIME.directory != directory or _IDENTITY.archive != archive_path:
                raise VideoError("RUNTIME_IDENTITY_CONFLICT")
            paths = _dll_paths(directory, {name for name, _ in _IDENTITY.paths})
            if _runtime_identity(archive_path, paths) != _IDENTITY:
                raise VideoError("RUNTIME_FILES_CHANGED_RESTART_REQUIRED")
            _check_collisions(paths, require_bridge=True)
            return _RUNTIME
        paths = _verified_files(directory)
        identity = _runtime_identity(archive_path, paths)
        _check_collisions(paths, reject_preloaded=True)
        try:
            _PINNED_LIBRARY = c.CDLL(str(paths[BRIDGE_NAME]), winmode=_FLAGS)
            _check_collisions(paths, require_bridge=True)
            _RUNTIME = Runtime(bind(_PINNED_LIBRARY), directory)
            _IDENTITY = identity
        except (OSError, VideoError) as exc:
            _LOAD_FAILED = True
            if isinstance(exc, VideoError):
                raise
            raise VideoError("RUNTIME_LOAD_FAILED") from None
        return _RUNTIME


def stage_owner_runtime(bridge: str | Path, archive: str | Path, directory: str | Path) -> Path:
    """Diagnostic-only staging into a new directory. No download or extraction
    of arbitrary archive entries; use load_runtime to verify before execution.
    Existing directories are intentionally never overwritten.
    """
    bridge = _local_path(bridge)
    with bridge.open("rb") as stream:
        actual = _digest(stream)
        if actual != BRIDGE_SHA256:
            raise _bridge_hash_error("RUNTIME_BRIDGE_HASH_MISMATCH", actual)
    _check_pe(bridge)
    directory = Path(directory)
    if not directory.is_absolute() or directory.name in ("", ".", ".."):
        raise VideoError("RUNTIME_ABSOLUTE_PATH_REQUIRED")
    parent = _local_path(directory.parent, directory=True)
    target = parent / directory.name
    with _sdk(archive) as (package, dlls):
        target.mkdir()
        try:
            shutil.copyfile(bridge, target / BRIDGE_NAME)
            for name, info in dlls.items():
                with package.open(info) as source, (target / name).open("xb") as output:
                    shutil.copyfileobj(source, output)
        except BaseException:
            shutil.rmtree(target, ignore_errors=True)
            raise
    return target
