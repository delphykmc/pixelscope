"""Portable deterministic tests for the diagnostic metadata candidate map."""

import sys
import unittest
from copy import deepcopy
from unittest.mock import patch

from cold_seek_sample_map import Ineligible, bounded_output, build_candidate, verify_decoded


def fixture():
    # Decode order: I(0), P(3), B(1), B(2), I(6), B(4), B(5).
    # Sample 6 is clipped by a trailing edit; key 6 must not anchor B(4/5).
    info = {
        "format": {"format_name": "mov,mp4,m4a,3gp,3g2,mj2"},
        "streams": [
            {
                "codec_name": "hevc",
                "field_order": "progressive",
                "nb_frames": "7",
                "start_pts": 0,
                "duration_ts": 6,
                "time_base": "1/30",
            }
        ],
    }
    packets = [
        {
            "pts": pts,
            "dts": i - 2,
            "duration": 1,
            "pos": str(80 + i * 100),
            "size": "100",
            "flags": "K__" if i == 0 else "KD_" if i == 4 else "___",
        }
        for i, pts in enumerate([0, 3, 1, 2, 6, 4, 5])
    ]
    return info, packets


class SampleMapTests(unittest.TestCase):
    def test_unknown_field_order_requires_progressive_decoded_evidence(self):
        info, packets = fixture()
        info["streams"][0]["field_order"] = "unknown"
        candidate = build_candidate(info, packets)
        frames = [{"best_effort_timestamp": i, "interlaced_frame": 0} for i in range(6)]
        self.assertTrue(
            verify_decoded(candidate, frames, require_progressive=True)["decoded_pts_match"]
        )
        frames[2]["interlaced_frame"] = 1
        with self.assertRaisesRegex(Ineligible, "INTERLACED_DECODED_FRAME"):
            verify_decoded(candidate, frames, require_progressive=True)
        info["streams"][0]["field_order"] = "tt"
        with self.assertRaisesRegex(Ineligible, "FIELD_ORDER_UNVERIFIED"):
            build_candidate(info, packets)

    def test_b_frames_tail_edit_and_exact_oracle(self):
        info, packets = fixture()
        candidate = build_candidate(info, packets)
        self.assertEqual(candidate.pts, tuple(range(6)))
        self.assertEqual(candidate.discarded, 1)
        self.assertTrue(candidate.reordered)
        self.assertFalse(candidate.variable_intervals)
        self.assertEqual(candidate.packet_distances, (0, 2, 3, 1, 5, 6))
        result = verify_decoded(candidate, [{"best_effort_timestamp": i} for i in range(6)])
        self.assertTrue(result["decoded_pts_match"])
        self.assertIsNone(result["first_mismatch_ordinal"])

    def test_open_gop_key_later_in_presentation_order_uses_previous_key(self):
        info, packets = fixture()
        info["streams"][0]["duration_ts"] = 7
        packets[4]["flags"] = "K__"
        candidate = build_candidate(info, packets)
        self.assertEqual(candidate.packet_distances[4:7], (5, 6, 0))

    def test_variable_intervals_without_fps_derived_ordinals(self):
        info, packets = fixture()
        info["streams"][0]["duration_ts"] = 10
        mapping = {0: 0, 1: 1, 2: 3, 3: 4, 4: 6, 5: 9, 6: 10}
        for packet in packets:
            packet["pts"] = mapping[packet["pts"]]
        candidate = build_candidate(info, packets)
        self.assertEqual(candidate.pts, (0, 1, 3, 4, 6, 9))
        self.assertTrue(candidate.variable_intervals)

    def test_oracle_rejects_missing_extra_reordered_or_changed_frame(self):
        candidate = build_candidate(*fixture())
        for pts, first_mismatch in [
            ([0, 1, 3, 4, 5], 2),
            ([0, 1, 2, 3, 4, 5, 6], 6),
            ([0, 2, 1, 3, 4, 5], 1),
            ([0, 1, 2, 3, 4, 6], 5),
            ([0, 1, 2, 3, 4], 5),
        ]:
            with self.subTest(pts=pts):
                result = verify_decoded(candidate, [{"best_effort_timestamp": p} for p in pts])
                self.assertFalse(result["decoded_pts_match"])
                self.assertEqual(result["first_mismatch_ordinal"], first_mismatch)
        with self.assertRaisesRegex(Ineligible, "MISSING_BEST_EFFORT_TIMESTAMP"):
            verify_decoded(candidate, [{}])

    def test_file_extent_and_output_limits(self):
        info, packets = fixture()
        with self.assertRaisesRegex(Ineligible, "PACKET_OUTSIDE_FILE"):
            build_candidate(info, packets, file_size=100)
        packets[1]["pos"] = "150"
        with self.assertRaisesRegex(Ineligible, "OVERLAPPING_PACKET_EXTENTS"):
            build_candidate(info, packets)
        with patch("cold_seek_sample_map.MAX_OUTPUT_BYTES", 1024):
            self.assertEqual(
                bounded_output([sys.executable, "-c", "print('ok')"], 10).strip(), b"ok"
            )
            with self.assertRaisesRegex(Ineligible, "PROBE_OUTPUT_LIMIT"):
                bounded_output([sys.executable, "-c", "print('x'*2000)"], 10)

    def test_invalid_metadata_and_packets_fall_back(self):
        info, packets = fixture()
        with self.assertRaisesRegex(Ineligible, "PACKET_COUNT_MISMATCH"):
            build_candidate(info, packets[:-1])
        for index, change, reason in [
            (1, {"pts": "N/A"}, "MISSING_PTS"),
            (2, {"pts": 3}, "AMBIGUOUS_PTS_OR_DTS"),
            (2, {"dts": -1}, "AMBIGUOUS_PTS_OR_DTS"),
            (1, {"pos": packets[0]["pos"]}, "PACKET_POSITION_OR_SIZE"),
            (1, {"flags": "_C_"}, "UNSUPPORTED_PACKET_FLAGS"),
            (1, {"flags": "_D_"}, "UNSUPPORTED_EDIT_DISCARD"),
            (4, {"flags": "K__"}, "PTS_OUTSIDE_PRESENTATION_RANGE"),
            (0, {"flags": "___"}, "NO_BACKWARD_KEY_CANDIDATE"),
            (6, {"duration": 2}, "PRESENTATION_TAIL_MISMATCH"),
        ]:
            with self.subTest(change=change):
                changed = deepcopy(packets)
                changed[index].update(change)
                with self.assertRaisesRegex(Ineligible, reason):
                    build_candidate(info, changed)
        info["streams"][0]["nb_frames"] = "18001"
        with self.assertRaisesRegex(Ineligible, "SAMPLE_LIMIT"):
            build_candidate(info, packets)


if __name__ == "__main__":
    unittest.main()
