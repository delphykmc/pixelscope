"""V01 synthetic capability probe. Output contains only allowlisted observations."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import shutil
import tempfile
import time
import tracemalloc
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from pixelscope.io.video_decoder import OpenCVVideoDecoder, VideoSourceRevision
from scripts.video_v01_fixtures import (
    ENCODERS,
    FIXTURE_DIR,
    FPS,
    FRAME_COUNT,
    HEIGHT,
    WIDTH,
    truth_rgb,
    verify_truth,
)


def _digest(rgb: np.ndarray[Any, Any]) -> bytes:
    return hashlib.sha256(memoryview(rgb)).digest()


def probe(path: Path, count: int, width: int, height: int) -> dict[str, Any]:
    """Compare candidate seek to a truth-checked sequential decode; no pixel export."""
    source = VideoSourceRevision.capture(path)
    hashes: list[bytes] = []
    valid_truth = 0
    eos_no_frame = False
    payload_bytes = 0
    decoder = OpenCVVideoDecoder(source)
    metadata = decoder.metadata
    start = time.perf_counter()
    try:
        for index in range(count):
            frame = decoder.read()
            if frame is None:
                break
            valid_truth += verify_truth(frame.rgb, index, width, height)
            hashes.append(_digest(frame.rgb))
            payload_bytes = max(payload_bytes, frame.rgb.nbytes)
        eos_no_frame = decoder.read() is None
        decoder.assert_unchanged()
    finally:
        decoder.close()
    sequential_ms = (time.perf_counter() - start) * 1000

    # All expected positions in a non-monotonic permutation, then repeats.
    indices = list(range(count - 1, -1, -2)) + list(range(count % 2, count, 2))
    indices = list(dict.fromkeys(indices + list(range(count)))) + [0, count - 1, 0]
    seek_times: list[float] = []
    matches = 0
    seek = OpenCVVideoDecoder(source)
    try:
        for index in indices:
            started = time.perf_counter()
            frame = seek.seek_candidate(index)
            seek_times.append((time.perf_counter() - started) * 1000)
            if frame is not None and index < len(hashes) and _digest(frame.rgb) == hashes[index]:
                matches += 1
        out_of_range_no_frame = seek.seek_candidate(count) is None
        seek.assert_unchanged()
    finally:
        seek.close()

    exact = valid_truth == count and len(hashes) == count and eos_no_frame
    seek_pass = matches == len(indices) and out_of_range_no_frame
    return {
        "backend": metadata.backend,
        "fourcc_hint": metadata.fourcc_hint,
        "reported_fps": metadata.reported_fps,
        "reported_frame_count": metadata.reported_frame_count,
        "timestamp_mode": metadata.timestamp_mode,
        "width": width,
        "height": height,
        "expected_frames": count,
        "decoded_frames": len(hashes),
        "truth_matches": valid_truth,
        "end_no_frame": eos_no_frame,
        "seek_attempts": len(indices),
        "seek_matches": matches,
        "seek_out_of_range_no_frame": out_of_range_no_frame,
        "sequential_ms": round(sequential_ms, 3),
        "sequential_decode_hash_check_fps": round(len(hashes) * 1000 / sequential_ms, 3),
        "seek_p50_ms": round(float(np.percentile(seek_times, 50)), 3),
        "seek_p95_ms": round(float(np.percentile(seek_times, 95)), 3),
        "max_rgb_payload_bytes": payload_bytes,
        "pass": exact and seek_pass,
    }


def _write_benchmark(path: Path, width: int, height: int, count: int) -> None:
    writer = cv2.VideoWriter(
        str(path), cv2.CAP_FFMPEG, cv2.VideoWriter_fourcc(*"mp4v"), FPS, (width, height)
    )
    try:
        if not writer.isOpened():
            raise RuntimeError("Synthetic MP4 writer unavailable")
        for index in range(count):
            writer.write(cv2.cvtColor(truth_rgb(index, width, height), cv2.COLOR_RGB2BGR))
    finally:
        writer.release()


def _allocation_observation(path: Path, count: int) -> int:
    """Python-traced allocation peak only, not native codec RSS or a memory bound."""
    tracemalloc.start()
    try:
        decoder = OpenCVVideoDecoder(VideoSourceRevision.capture(path))
        try:
            for _ in range(count):
                if decoder.read() is None:
                    raise RuntimeError("Benchmark decode did not deliver all frames")
        finally:
            decoder.close()
        return tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--performance", action="store_true", help="Also probe FHD/UHD MP4V")
    parser.add_argument("--work-dir", type=Path, help="Optional existing local/network directory")
    args = parser.parse_args()
    results: dict[str, Any] = {
        "python": platform.python_version(),
        "opencv": cv2.__version__,
        "numpy": np.__version__,
        "platform": platform.system(),
        "fixtures": {},
    }
    # Copy committed fixtures to chosen filesystem. A Unicode path exercises
    # file opening without requiring owner videos or logging sensitive paths.
    with tempfile.TemporaryDirectory(prefix="video-v01-", dir=args.work_dir) as directory:
        root = Path(directory)
        for label, (filename, _) in ENCODERS.items():
            path = root / ("영상-" + filename)
            try:
                shutil.copyfile(FIXTURE_DIR / filename, path)
                results["fixtures"][label] = probe(path, FRAME_COUNT, WIDTH, HEIGHT)
            except Exception as exc:
                results["fixtures"][label] = {"pass": False, "error_type": type(exc).__name__}
        if args.performance:
            for label, width, height in (("fhd", 1920, 1080), ("uhd", 3840, 2160)):
                path = root / f"{label}.mp4"
                try:
                    _write_benchmark(path, width, height, 24)
                    row = probe(path, 24, width, height)
                    row["python_traced_peak_bytes"] = _allocation_observation(path, 24)
                    results["fixtures"][label] = row
                except Exception as exc:
                    results["fixtures"][label] = {"pass": False, "error_type": type(exc).__name__}
    results["pass"] = all(row["pass"] for row in results["fixtures"].values())
    print(json.dumps(results, indent=2))
    return 0 if results["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
