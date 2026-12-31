"""Diagnostic only: compare MOV/MP4 packet presentation order with decoder EOF.

A candidate map is not a verified native frame index. No viewer/seek policy
uses it until a later slice proves random-access frame identity.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from time import perf_counter
from typing import Any

MAX_SAMPLES = 18_000
MAX_SECONDS = 600
MAX_OUTPUT_BYTES = 16 * 1024 * 1024
TAIL_TOLERANCE = Fraction(5, 1000)


class Ineligible(ValueError):
    """Conservative fallback reason, not an input rejection by the Viewer."""


@dataclass(frozen=True)
class Sample:
    pts: int
    dts: int
    duration: int
    key: bool
    discard: bool


@dataclass(frozen=True)
class Candidate:
    pts: tuple[int, ...]
    packet_distances: tuple[int, ...]
    discarded: int
    reordered: bool
    variable_intervals: bool


def integer(row: dict[str, Any], key: str) -> int:
    value = row.get(key)
    if isinstance(value, bool) or not isinstance(value, int | str):
        raise Ineligible(f"MISSING_{key.upper()}")
    try:
        return int(value)
    except ValueError:
        raise Ineligible(f"MISSING_{key.upper()}") from None


def stream_bounds(info: dict[str, Any]) -> tuple[int, int, int, Fraction]:
    streams = info.get("streams", [])
    if len(streams) != 1 or not info.get("format", {}).get("format_name", "").startswith("mov,"):
        raise Ineligible("NOT_MOV_MP4")
    stream = streams[0]
    if stream.get("codec_name") not in ("h264", "hevc"):
        raise Ineligible("UNSUPPORTED_CODEC")
    if stream.get("field_order") not in (None, "unknown", "progressive"):
        raise Ineligible("FIELD_ORDER_UNVERIFIED")
    count = integer(stream, "nb_frames")
    start = integer(stream, "start_pts")
    duration = integer(stream, "duration_ts")
    try:
        time_base = Fraction(stream.get("time_base", "0"))
    except (ValueError, TypeError, ZeroDivisionError):
        raise Ineligible("INVALID_TIME_BASE") from None
    if time_base <= 0 or not 0 < duration * time_base <= MAX_SECONDS:
        raise Ineligible("DURATION_LIMIT")
    if not 0 < count <= MAX_SAMPLES:
        raise Ineligible("SAMPLE_LIMIT")
    return count, start, duration, time_base


def build_candidate(
    info: dict[str, Any], packets: list[dict[str, Any]], *, file_size: int | None = None
) -> Candidate:
    count, start, duration, time_base = stream_bounds(info)
    if len(packets) != count:
        raise Ineligible("PACKET_COUNT_MISMATCH")
    end = start + duration
    samples: list[Sample] = []
    positions: set[int] = set()
    extents: list[tuple[int, int]] = []
    seen_pts: set[int] = set()
    discarded = 0
    for packet in packets:
        pts = integer(packet, "pts")
        dts = integer(packet, "dts")
        sample_duration = integer(packet, "duration")
        pos, size = integer(packet, "pos"), integer(packet, "size")
        flags = packet.get("flags", "")
        if not isinstance(flags, str) or not flags or set(flags) - {"K", "D", "_"}:
            raise Ineligible("UNSUPPORTED_PACKET_FLAGS")
        if pos < 0 or size <= 0 or pos in positions:
            raise Ineligible("PACKET_POSITION_OR_SIZE")
        if pts in seen_pts or (samples and dts <= samples[-1].dts):
            raise Ineligible("AMBIGUOUS_PTS_OR_DTS")
        if sample_duration <= 0:
            raise Ineligible("INVALID_PACKET_DURATION")
        discard = "D" in flags
        if discard:
            discarded += 1
            # Only bounded trailing edit-list exclusion is understood in this slice.
            if pts < end or discarded > 2:
                raise Ineligible("UNSUPPORTED_EDIT_DISCARD")
        elif not start <= pts < end:
            raise Ineligible("PTS_OUTSIDE_PRESENTATION_RANGE")
        if file_size is not None and pos + size > file_size:
            raise Ineligible("PACKET_OUTSIDE_FILE")
        positions.add(pos)
        extents.append((pos, pos + size))
        seen_pts.add(pts)
        samples.append(Sample(pts, dts, sample_duration, "K" in flags, discard))
    extents.sort()
    if any(right[0] < left[1] for left, right in zip(extents[:-1], extents[1:], strict=True)):
        raise Ineligible("OVERLAPPING_PACKET_EXTENTS")
    present = sorted((s for s in samples if not s.discard), key=lambda s: s.pts)
    if not present or present[0].pts != start:
        raise Ineligible("PRESENTATION_START_MISMATCH")
    if abs((present[-1].pts + present[-1].duration - end) * time_base) > TAIL_TOLERANCE:
        raise Ineligible("PRESENTATION_TAIL_MISMATCH")
    distances: dict[int, int] = {}
    key_pts: list[int] = []
    key_indices: list[int] = []
    for index, sample in enumerate(samples):
        if sample.key and not sample.discard:
            if key_pts and sample.pts <= key_pts[-1]:
                raise Ineligible("AMBIGUOUS_KEY_PTS")
            key_pts.append(sample.pts)
            key_indices.append(index)
        if not sample.discard:
            # Open-GOP leading pictures may display before their latest
            # decode-order key packet; fall back to the earlier key candidate.
            anchor = bisect_right(key_pts, sample.pts) - 1
            if anchor < 0:
                raise Ineligible("NO_BACKWARD_KEY_CANDIDATE")
            distances[sample.pts] = index - key_indices[anchor]
    pts_order = tuple(s.pts for s in present)
    decode_order = tuple(s.pts for s in samples if not s.discard)
    intervals = {b - a for a, b in zip(pts_order[:-1], pts_order[1:], strict=True)}
    return Candidate(
        pts_order,
        tuple(distances[pts] for pts in pts_order),
        discarded,
        pts_order != decode_order,
        len(intervals) > 1,
    )


def verify_decoded(
    candidate: Candidate, frames: list[dict[str, Any]], *, require_progressive=False
) -> dict[str, Any]:
    """Compare *every* presentation ordinal to sequential SW decoder output."""
    if len(frames) > MAX_SAMPLES:
        raise Ineligible("DECODED_FRAME_LIMIT")
    if require_progressive and any(integer(frame, "interlaced_frame") != 0 for frame in frames):
        raise Ineligible("INTERLACED_DECODED_FRAME")
    actual = tuple(integer(frame, "best_effort_timestamp") for frame in frames)
    mismatch = next(
        (i for i, (p, a) in enumerate(zip(candidate.pts, actual, strict=False)) if p != a),
        None,
    )
    if mismatch is None and len(actual) != len(candidate.pts):
        mismatch = min(len(actual), len(candidate.pts))
    return {
        "decoded_frames": len(actual),
        "decoded_pts_match": mismatch is None,
        "first_mismatch_ordinal": mismatch,
    }


def bounded_output(args: list[str], timeout: float) -> bytes:
    """Bound memory independently of untrusted container counts, including EOF oracle."""
    started = perf_counter()
    with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as process:
        assert process.stdout is not None
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(process.stdout.read, MAX_OUTPUT_BYTES + 1)
            try:
                output = future.result(timeout=timeout)
                if len(output) > MAX_OUTPUT_BYTES:
                    raise Ineligible("PROBE_OUTPUT_LIMIT")
                if process.wait(timeout=max(0, timeout - (perf_counter() - started))):
                    raise Ineligible("FFPROBE_REPORTED_ERROR")
                return output
            except (TimeoutError, subprocess.TimeoutExpired):
                process.kill()
                raise Ineligible("PROBE_TIMEOUT") from None
            except BaseException:
                process.kill()
                raise


def probe(ffprobe: Path, source: Path, entries: str, timeout: float, *, bounded=False):
    args = [str(ffprobe), "-v", "error", "-select_streams", "v:0"]
    if bounded:
        # Cap demux work even on inconsistent metadata. A truncated map falls
        # back via exact sample-count / oracle checks rather than pretending EOF.
        args += ["-read_intervals", f"%+#{MAX_SAMPLES + 1}"]
    args += ["-show_entries", entries, "-of", "json", str(source)]
    before = perf_counter()
    output = bounded_output(args, timeout)
    elapsed = (perf_counter() - before) * 1000
    # stderr is merged, so an FFprobe error alongside JSON also fails parsing.
    return json.loads(output), elapsed


def audit(ffprobe: Path, source: Path, timeout: float, verify: bool) -> dict[str, Any]:
    result: dict[str, Any] = {
        "candidate_eligible": False,
        "decoded_pts_match": None,
        "reason": None,
    }
    try:
        source = source.resolve(strict=True)
        ffprobe = ffprobe.resolve(strict=True)
        if not source.is_file() or not ffprobe.is_file():
            raise Ineligible("LOCAL_FILES_REQUIRED")
        file_size = source.stat().st_size
        info, result["metadata_ms"] = probe(
            ffprobe,
            source,
            "stream=codec_name,field_order,nb_frames,start_pts,duration_ts,time_base:format=format_name",
            timeout,
        )
        count, _, _, _ = stream_bounds(info)
        result["field_order"] = info["streams"][0].get("field_order", "unknown")
        result["container_samples"] = count
        pack, result["packet_scan_ms"] = probe(
            ffprobe,
            source,
            "packet=pts,dts,duration,pos,size,flags",
            timeout,
            bounded=True,
        )
        candidate = build_candidate(info, pack.get("packets", []), file_size=file_size)
        result.update(
            candidate_eligible=True,
            presentation_samples=len(candidate.pts),
            discarded_samples=candidate.discarded,
            reordered_pts=candidate.reordered,
            variable_pts_intervals=candidate.variable_intervals,
            max_key_packet_distance=max(candidate.packet_distances),
            p95_key_packet_distance=sorted(candidate.packet_distances)[
                (95 * len(candidate.pts) + 99) // 100 - 1
            ],
        )
        if verify:
            decoded, result["sequential_decode_ms"] = probe(
                ffprobe, source, "frame=best_effort_timestamp,interlaced_frame", timeout
            )
            result.update(
                verify_decoded(candidate, decoded.get("frames", []), require_progressive=True)
            )
            if not result["decoded_pts_match"]:
                result["candidate_eligible"] = False
                result["reason"] = "DECODED_PRESENTATION_MISMATCH"
    except Ineligible as exc:
        result.update(candidate_eligible=False, reason=str(exc))
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, AttributeError):
        result.update(candidate_eligible=False, reason="PROBE_FAILED")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ffprobe", required=True, type=Path)
    parser.add_argument("--video", required=True, type=Path)
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--verify-decoded", action="store_true")
    parser.add_argument("--expect-match", action="store_true", help="Fail unless oracle matches")
    args = parser.parse_args()
    if not 0 < args.timeout <= 600:
        parser.error("--timeout must be in (0, 600]")
    result = audit(args.ffprobe, args.video, args.timeout, args.verify_decoded or args.expect_match)
    print(json.dumps(result, indent=2))
    if args.expect_match and not (result["candidate_eligible"] and result["decoded_pts_match"]):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
