"""Best-effort metadata explanation for a rejected OPEN; never on playback path."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from contextlib import suppress
from fractions import Fraction
from pathlib import Path, PurePosixPath
from threading import Event
from typing import Any

from ._abi import VideoError
from .runtime import _sdk


def _number(value: object) -> float:
    try:
        return float(str(value))
    except (ValueError, OverflowError):
        return 0.0


def _token(value: object) -> str:
    s = str(value)
    return s if re.fullmatch(r"[a-zA-Z0-9_.-]{1,40}", s) else "unknown"


def describe_metadata(
    data: dict[str, Any],
    seconds: int,
    *,
    phone_preview: bool = False,
    phone_comparison: bool = False,
) -> str:
    streams = data.get("streams", [])
    if len(streams) != 1:
        return "No unique video stream; metadata check inconclusive."
    s = streams[0]
    codec, pix, transfer, matrix, primaries = (
        _token(s.get(k, "unknown"))
        for k in ("codec_name", "pix_fmt", "color_transfer", "color_space", "color_primaries")
    )
    w, h = _number(s.get("width")), _number(s.get("height"))
    duration = _number(s.get("duration")) or _number(data.get("format", {}).get("duration"))
    rates = []
    for key in ("r_frame_rate", "avg_frame_rate"):
        with suppress(ValueError, ZeroDivisionError, OverflowError):
            rates.append(float(Fraction(str(s.get(key)))))
    reasons = []
    if codec not in ("h264", "hevc", "unknown"):
        reasons.append("UNSUPPORTED_CODEC")
    width, height = (max(w, h), min(w, h)) if phone_preview else (w, h)
    if not (0 < width <= 3840 and 0 < height <= 2160):
        reasons.append("UNSUPPORTED_DIMENSIONS")
    full_clip = phone_preview and seconds == 0 and not phone_comparison
    low, high = (1, 120) if full_clip or phone_comparison else (29.9, 30.1)
    if rates and all(not low <= r <= high for r in rates):
        reasons.append("UNSUPPORTED_NOMINAL_FPS")
    if full_clip:
        if not 0 < duration <= 600:
            reasons.append("FULL_CLIP_DURATION_LIMIT_OR_UNKNOWN")
        if not 0 < _number(s.get("nb_frames")) <= 18000:
            reasons.append("FULL_CLIP_FRAME_COUNT_LIMIT_OR_UNKNOWN")
    if not phone_comparison and duration > 0 and duration + 0.05 < seconds:
        reasons.append("INSUFFICIENT_CLIP_DURATION (reduce Prefix)")
    if s.get("field_order") not in (None, "unknown", "progressive"):
        reasons.append("INTERLACED")
    hdr_compatible = (
        phone_preview
        and codec == "hevc"
        and transfer in ("smpte2084", "arib-std-b67")
        and matrix == "bt2020nc"
        and primaries == "bt2020"
    )
    if transfer in ("smpte2084", "arib-std-b67") and not hdr_compatible:
        reasons.append("UNSUPPORTED_HDR_TRANSFER")
    if matrix not in ("bt709", "unknown", "unspecified") and not hdr_compatible:
        reasons.append("UNSUPPORTED_COLOR_MATRIX")
    if primaries not in ("bt709", "unknown", "unspecified") and not hdr_compatible:
        reasons.append("UNSUPPORTED_COLOR_PRIMARIES")
    has_matrix = any(
        d.get("side_data_type") == "Display Matrix" for d in s.get("side_data_list", [])
    )
    if has_matrix and not phone_preview:
        reasons.append("UNSUPPORTED_DISPLAY_MATRIX")
    rate_text = "/".join(f"{r:.3f}" for r in rates) or "unknown"
    details = (
        f"{codec}/{pix}, {w:.0f}x{h:.0f}, fps {rate_text}, {duration:.2f}s, "
        f"{transfer}/{matrix}/{primaries}"
    )
    if hdr_compatible:
        details += ", HDR-to-SDR preview candidate"
    if has_matrix and phone_preview:
        details += ", display matrix present (native orthogonality check)"
    return (
        details
        + " — "
        + (", ".join(reasons) or "No clear metadata violation; native rejection not resolved.")
    )


def inspect_rejected_sources(
    paths: tuple[str, ...],
    seconds: int,
    archive: str,
    cancel: Event | None = None,
    *,
    phone_comparison: bool = False,
) -> str:
    """Run the exact pinned SDK's ffprobe in isolation; return path-free observations."""
    try:
        with tempfile.TemporaryDirectory(prefix="pixelscope-video-diag-") as tmp:
            directory = Path(tmp)
            with _sdk(archive) as (package, dlls):
                candidates = [
                    i
                    for i in package.infolist()
                    if PurePosixPath(i.filename).name.lower() == "ffprobe.exe"
                    and PurePosixPath(i.filename).parent
                    in {PurePosixPath(d.filename).parent for d in dlls.values()}
                ]
                if len(candidates) != 1:
                    return "Metadata check unavailable (SDK_FFPROBE_INVENTORY)."
                exe = directory / "ffprobe.exe"
                for filename, info in (*dlls.items(), (exe.name, candidates[0])):
                    if cancel is not None and cancel.is_set():
                        return "Metadata inspection cancelled."
                    with package.open(info) as src, (directory / filename).open("xb") as dst:
                        shutil.copyfileobj(src, dst)
            env = dict(os.environ)
            env["PATH"] = str(Path(env.get("SystemRoot", r"C:\Windows")) / "System32")
            results = []
            for index, path in enumerate(paths, 1):
                if cancel is not None and cancel.is_set():
                    return "Metadata inspection cancelled."
                try:
                    result = subprocess.run(
                        [
                            str(exe),
                            "-v",
                            "error",
                            "-protocol_whitelist",
                            "file",
                            "-select_streams",
                            "v",
                            "-show_entries",
                            "stream=codec_name,pix_fmt,width,height,color_transfer,color_space,"
                            "color_primaries,field_order,r_frame_rate,avg_frame_rate,"
                            "duration,nb_frames:"
                            "stream_side_data=side_data_type:format=duration",
                            "-of",
                            "json",
                            "-i",
                            path,
                        ],
                        capture_output=True,
                        timeout=5,
                        cwd=directory,
                        env=env,
                        creationflags=0x08000000 if os.name == "nt" else 0,
                        check=False,
                    )
                    detail = (
                        describe_metadata(
                            json.loads(result.stdout),
                            seconds,
                            phone_preview=len(paths) == 1 or phone_comparison,
                            phone_comparison=phone_comparison,
                        )
                        if result.returncode == 0
                        else "Metadata read failed."
                    )
                except (OSError, subprocess.TimeoutExpired, ValueError, TypeError, AttributeError):
                    detail = "Metadata inspection failed or timed out."
                results.append(f"Source {index}: {detail}")
            return "\n".join(results)
    except (OSError, VideoError):
        return "Metadata inspection unavailable (pinned SDK preparation failed)."
