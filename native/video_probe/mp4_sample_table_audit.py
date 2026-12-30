"""Compare the metadata-only C++ table map to independent demux and decoder PTS.

Neither equality nor a sync-sample flag proves random-access pixel identity.
The Viewer does not consume this diagnostic map.
"""

from __future__ import annotations

import argparse
import json
from fractions import Fraction
from pathlib import Path
from typing import Any

from cold_seek_sample_map import (
    Ineligible,
    bounded_output,
    build_candidate,
    integer,
    probe,
    stream_bounds,
    verify_decoded,
)


def compare_table(
    table: dict[str, Any], info: dict[str, Any], packets: list[dict[str, Any]]
) -> dict[str, Any]:
    count, start, duration, time_base = stream_bounds(info)
    if (
        start != 0
        or table["codec"] != info["streams"][0]["codec_name"]
        or Fraction(1, table["timescale"]) != time_base
        or table["duration_ts"] != duration
        or len(table["samples"]) != count
    ):
        raise Ineligible("TABLE_STREAM_METADATA_MISMATCH")
    candidate = build_candidate(info, packets, file_size=table["file_size"])
    for i, (sample, packet) in enumerate(zip(table["samples"], packets, strict=True)):
        for key in ("pts", "dts", "pos", "size"):
            if sample[key] != integer(packet, key):
                return {
                    "packet_map_match": False,
                    "first_mismatch_sample": i,
                    "first_mismatch_field": key,
                }
        flags = packet["flags"]
        for key, flag in (("key", "K"), ("discard", "D")):
            if sample[key] != (flag in flags):
                return {
                    "packet_map_match": False,
                    "first_mismatch_sample": i,
                    "first_mismatch_field": key,
                }
    # stts decode deltas are deliberately not compared to AVPacket.duration.
    # In VFR with reorder, the latter need not equal a decode delta.
    pts = tuple(table["samples"][item["sample"]]["pts"] for item in table["presentation"])
    distances = tuple(item["sample"] - item["key_candidate"] for item in table["presentation"])
    if pts != candidate.pts or distances != candidate.packet_distances:
        raise Ineligible("TABLE_PRESENTATION_MAP_MISMATCH")
    return {
        "packet_map_match": True,
        "presentation_samples": len(pts),
        "discarded_samples": candidate.discarded,
        "reordered_pts": candidate.reordered,
        "variable_pts_intervals": candidate.variable_intervals,
        "max_key_packet_distance": max(distances),
    }


def stamp(source: Path) -> tuple[int, int, int, int, int]:
    info = source.stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def audit(table_probe: Path, ffprobe: Path, source: Path, timeout: float) -> dict[str, Any]:
    report: dict[str, Any] = {
        "table_candidate": False,
        "packet_map_match": None,
        "decoded_pts_match": None,
        "reason": None,
    }
    try:
        source = source.resolve(strict=True)
        table_probe = table_probe.resolve(strict=True)
        ffprobe = ffprobe.resolve(strict=True)
        if not all(p.is_file() for p in (source, table_probe, ffprobe)):
            raise Ineligible("LOCAL_FILES_REQUIRED")
        before = stamp(source)
        table = json.loads(bounded_output([str(table_probe), str(source)], timeout))
        report.update(
            {
                k: table[k]
                for k in ("table_candidate", "reason", "table_ms", "metadata_bytes", "file_size")
                if k in table
            }
        )
        if not table["table_candidate"]:
            return report
        if table["file_size"] != before[2]:
            raise Ineligible("SOURCE_CHANGED")
        info, report["demux_metadata_ms"] = probe(
            ffprobe,
            source,
            "stream=codec_name,field_order,nb_frames,start_pts,duration_ts,time_base:format=format_name",
            timeout,
        )
        packet_data, report["packet_scan_ms"] = probe(
            ffprobe, source, "packet=pts,dts,duration,pos,size,flags", timeout, bounded=True
        )
        packets = packet_data.get("packets", [])
        report.update(compare_table(table, info, packets))
        if not report["packet_map_match"]:
            raise Ineligible("TABLE_PACKET_MISMATCH")
        candidate = build_candidate(info, packets, file_size=table["file_size"])
        decoded, report["sequential_decode_ms"] = probe(
            ffprobe, source, "frame=best_effort_timestamp", timeout
        )
        report.update(verify_decoded(candidate, decoded.get("frames", [])))
        if stamp(source) != before:
            report.update(packet_map_match=None, decoded_pts_match=None)
            raise Ineligible("SOURCE_CHANGED")
        if not report["decoded_pts_match"]:
            raise Ineligible("DECODED_PRESENTATION_MISMATCH")
    except Ineligible as exc:
        report["reason"] = str(exc)
    except (
        OSError,
        ValueError,
        TypeError,
        AttributeError,
        KeyError,
        IndexError,
        ZeroDivisionError,
    ):
        report["reason"] = "AUDIT_FAILED"
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--table-probe", required=True, type=Path)
    parser.add_argument("--ffprobe", required=True, type=Path)
    parser.add_argument("--video", required=True, type=Path)
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--expect-match", action="store_true")
    args = parser.parse_args()
    if not 0 < args.timeout <= 600:
        parser.error("--timeout must be in (0, 600]")
    report = audit(args.table_probe, args.ffprobe, args.video, args.timeout)
    print(json.dumps(report, indent=2))
    success = (
        report["table_candidate"]
        and report["packet_map_match"]
        and report["decoded_pts_match"]
        and report["reason"] is None
    )
    return int(args.expect_match and not success)


if __name__ == "__main__":
    raise SystemExit(main())
