"""Shorten a single-track synthetic MP4 edit list, preserving its sample table."""

import argparse
import struct
from pathlib import Path


def find_box(data: bytearray, start: int, end: int, name: bytes) -> tuple[int, int]:
    cursor = start
    while cursor + 8 <= end:
        size, kind = struct.unpack_from(">I4s", data, cursor)
        assert 8 <= size <= end - cursor, "fixture must use ordinary bounded boxes"
        if kind == name:
            return cursor + 8, cursor + size
        cursor += size
    raise AssertionError(f"fixture lacks box {name!r}")


def trim(source: Path, output: Path, removed: int) -> None:
    data = bytearray(source.read_bytes())
    moov = find_box(data, 0, len(data), b"moov")
    mvhd, _ = find_box(data, *moov, b"mvhd")
    trak = find_box(data, *moov, b"trak")
    tkhd, _ = find_box(data, *trak, b"tkhd")
    edts = find_box(data, *trak, b"edts")
    elst, end = find_box(data, *edts, b"elst")
    assert data[mvhd] == data[tkhd] == data[elst] == 0
    assert end - elst == 20 and struct.unpack_from(">I", data, elst + 4)[0] == 1
    timescale, movie_duration = struct.unpack_from(">II", data, mvhd + 12)
    edit_duration, media_time, rate = struct.unpack_from(">IiI", data, elst + 8)
    assert media_time == 0 and rate == 0x10000 and movie_duration == edit_duration
    assert movie_duration * 30 == 12 * timescale, "fixture must have 12 frames at 30 fps"
    duration = ((12 - removed) * timescale - 1) // 30
    assert duration > 0
    for offset in (mvhd + 16, tkhd + 20, elst + 8):
        struct.pack_into(">I", data, offset, duration)
    output.write_bytes(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--removed", type=int, choices=(1, 2, 3), required=True)
    args = parser.parse_args()
    trim(args.source, args.output, args.removed)
