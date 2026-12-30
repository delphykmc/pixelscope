"""Exercise the portable C++ table parser with minimal synthetic box structures.

These fixtures contain dummy sample bytes and intentionally do not establish
decoder compatibility. Real FFmpeg-encoded fixtures are checked independently
by mp4_sample_table_audit.py.
"""

import argparse
import json
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

PROBE: Path | None = None


def u32(*values):
    return struct.pack(">" + "I" * len(values), *values)


def box(kind, payload, *, extended=False):
    if extended:
        return struct.pack(">I4sQ", 1, kind, len(payload) + 16) + payload
    return struct.pack(">I4s", len(payload) + 8, kind) + payload


def fixture(
    *,
    faststart=False,
    wide=False,
    external=False,
    ctts_version=0,
    leading_edit=False,
    duplicate_track=False,
    overlap=False,
    outside=False,
    fragmented=False,
    oversized_count=False,
    broken_chunks=False,
    v1=False,
    variable=False,
    mdat_bytes=64,
):
    ftyp = box(b"ftyp", b"isom" + u32(0) + b"isom")
    mdat = box(b"mdat", bytes(mdat_bytes), extended=wide)

    def movie(offset):
        duration = 4 if variable else 3
        clock = (
            u32(0x01000000) + struct.pack(">QQIQ", 0, 0, 30, duration)
            if v1
            else u32(0, 0, 0, 30, duration)
        )
        mvhd = box(b"mvhd", clock)
        mdhd = box(b"mdhd", clock)
        hdlr = box(b"hdlr", u32(0, 0) + b"vide")
        edit = (
            u32(0x01000000, 1) + struct.pack(">QqI", duration, 2 if leading_edit else 1, 0x10000)
            if v1
            else u32(0, 1, duration, 2 if leading_edit else 1, 0x10000)
        )
        elst = box(b"elst", edit)
        ref = box(b"url ", u32(0 if external else 1))
        dinf = box(b"dinf", box(b"dref", u32(0, 1) + ref))
        visual = bytes(6) + b"\0\1" + bytes(70)
        stsd = box(b"stsd", u32(0, 1) + box(b"avc1", visual + box(b"avcC", b"\1")))
        stts = box(b"stts", u32(0, 3, 1, 1, 1, 2, 1, 1) if variable else u32(0, 1, 3, 1))
        ctts = box(b"ctts", u32(ctts_version << 24, 3, 1, 1, 1, 3 if variable else 2, 1, 0))
        stss = box(b"stss", u32(0, 1, 1))
        stsz = box(
            b"stsz",
            u32(0, 0, 3, 2, 3, 5) if variable else u32(0, 4, 18001 if oversized_count else 3),
        )
        stsc = box(b"stsc", u32(0, 2, 2 if broken_chunks else 1, 2, 1, 2, 1, 1))
        offsets = (offset, offset + (1 if overlap else 5 if variable else 8))
        if outside:
            offsets = (0, offsets[1])
        if wide:
            chunks = box(b"co64", u32(0, 2) + struct.pack(">QQ", *offsets))
        else:
            chunks = box(b"stco", u32(0, 2, *offsets))
        stbl = box(b"stbl", stsd + stts + ctts + stss + stsz + stsc + chunks)
        mdia = box(b"mdia", mdhd + hdlr + box(b"minf", dinf + stbl))
        trak = box(b"trak", box(b"edts", elst) + mdia)
        return box(b"moov", mvhd + trak + (trak if duplicate_track else b""))

    prefix = ftyp + (box(b"moof", b"") if fragmented else b"")
    if faststart:
        moov = movie(0)
        offset = len(prefix) + len(moov) + (16 if wide else 8)
        return prefix + movie(offset) + mdat
    offset = len(prefix) + (16 if wide else 8)
    return prefix + mdat + movie(offset)


class SampleTableTests(unittest.TestCase):
    def parse(self, data):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "fixture.mp4"
            path.write_bytes(data)
            assert PROBE is not None
            completed = subprocess.run(
                [str(PROBE), str(path)], check=True, capture_output=True, timeout=10
            )
            return json.loads(completed.stdout)

    def test_decode_presentation_order_and_metadata_only_io(self):
        for faststart, wide in ((False, False), (True, False), (False, True), (True, True)):
            with self.subTest(faststart=faststart, wide=wide):
                data = fixture(faststart=faststart, wide=wide, mdat_bytes=1024 * 1024)
                result = self.parse(data)
                self.assertTrue(result["table_candidate"], result)
                # Top-level ftyp payload (12 bytes) is skipped as well.
                self.assertEqual(result["metadata_bytes"], len(data) - 1024 * 1024 - 12)
                self.assertEqual([s["pts"] for s in result["samples"]], [0, 2, 1])
                self.assertEqual([s["dts"] for s in result["samples"]], [-1, 0, 1])
                self.assertEqual([p["sample"] for p in result["presentation"]], [0, 2, 1])
                self.assertEqual([p["key_candidate"] for p in result["presentation"]], [0, 0, 0])

    def test_version_one_clocks_and_variable_sizes_and_decode_deltas(self):
        data = fixture(faststart=True, wide=True, v1=True, variable=True)
        result = self.parse(data)
        self.assertTrue(result["table_candidate"], result)
        self.assertEqual(result["duration_ts"], 4)
        self.assertEqual([s["pts"] for s in result["samples"]], [0, 3, 2])
        self.assertEqual([s["dts"] for s in result["samples"]], [-1, 0, 2])
        self.assertEqual([s["decode_delta"] for s in result["samples"]], [1, 2, 1])
        self.assertEqual([s["size"] for s in result["samples"]], [2, 3, 5])
        self.assertEqual([p["sample"] for p in result["presentation"]], [0, 2, 1])

    def test_conservative_fallbacks(self):
        for kwargs, reason in [
            ({"ctts_version": 1}, "MP4_UNSUPPORTED_FULLBOX"),
            ({"external": True}, "MP4_EXTERNAL_DATA_REFERENCE"),
            ({"leading_edit": True}, "MP4_LEADING_EDIT_UNSUPPORTED"),
            ({"duplicate_track": True}, "MP4_MULTIPLE_VIDEO_TRACKS"),
            ({"overlap": True}, "MP4_OVERLAPPING_SAMPLES"),
            ({"outside": True}, "MP4_SAMPLE_OUTSIDE_MDAT"),
            ({"fragmented": True}, "MP4_FRAGMENTED"),
            ({"oversized_count": True}, "MP4_SAMPLE_LIMIT"),
            ({"broken_chunks": True}, "MP4_CHUNK_MAPPING_ORDER"),
        ]:
            with self.subTest(kwargs=kwargs):
                self.assertEqual(
                    self.parse(fixture(**kwargs)), {"table_candidate": False, "reason": reason}
                )

    def test_truncated_and_oversized_boxes(self):
        data = fixture()
        for malformed in (data[:-1], u32(0xFFFFFFFF) + data[4:], b"\0" * 4):
            result = self.parse(malformed)
            self.assertFalse(result["table_candidate"], result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--probe", required=True, type=Path)
    args, remaining = parser.parse_known_args()
    PROBE = args.probe.resolve(strict=True)
    unittest.main(argv=[__file__, *remaining])
