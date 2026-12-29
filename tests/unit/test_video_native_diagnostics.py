import unittest

from pixelscope.video.diagnostics import describe_metadata


class MetadataTests(unittest.TestCase):
    def test_phone_rejection_reports_all_metadata_violations(self):
        report = describe_metadata(
            {
                "streams": [
                    {
                        "codec_name": "hevc",
                        "pix_fmt": "yuv420p10le",
                        "width": 3840,
                        "height": 2160,
                        "duration": "14.9",
                        "avg_frame_rate": "25/1",
                        "r_frame_rate": "25/1",
                        "color_transfer": "arib-std-b67",
                        "color_space": "bt2020nc",
                        "color_primaries": "bt2020",
                        "field_order": "progressive",
                        "side_data_list": [{"side_data_type": "Display Matrix"}],
                    }
                ]
            },
            60,
        )
        for code in (
            "INSUFFICIENT_CLIP_DURATION",
            "UNSUPPORTED_NOMINAL_FPS",
            "UNSUPPORTED_HDR_TRANSFER",
            "UNSUPPORTED_COLOR_MATRIX",
            "UNSUPPORTED_COLOR_PRIMARIES",
            "UNSUPPORTED_DISPLAY_MATRIX",
        ):
            self.assertIn(code, report)
        self.assertIn("hevc/yuv420p10le", report)

    def test_no_unique_video_stream(self):
        self.assertIn("inconclusive", describe_metadata({"streams": [{}, {}]}, 60))

    def test_ambiguous_rate_is_not_claimed_as_native_failure(self):
        report = describe_metadata(
            {
                "streams": [
                    {
                        "codec_name": "h264",
                        "width": 1920,
                        "height": 1080,
                        "avg_frame_rate": "25/1",
                        "r_frame_rate": "30/1",
                    }
                ]
            },
            1,
        )
        self.assertNotIn("UNSUPPORTED_NOMINAL_FPS", report)
        self.assertIn("not resolved", report)

    def test_phone_candidate_metadata_not_falsely_rejected(self):
        data = {
            "streams": [
                {
                    "codec_name": "hevc",
                    "pix_fmt": "yuv420p10le",
                    "width": 2160,
                    "height": 3840,
                    "duration": "16.33",
                    "nb_frames": "488",
                    "avg_frame_rate": "298881/10000",
                    "r_frame_rate": "30/1",
                    "color_transfer": "arib-std-b67",
                    "color_space": "bt2020nc",
                    "color_primaries": "bt2020",
                    "field_order": "progressive",
                    "side_data_list": [{"side_data_type": "Display Matrix"}],
                }
            ]
        }
        report = describe_metadata(data, 0, phone_preview=True)
        self.assertNotIn("UNSUPPORTED_", report)
        self.assertNotIn("INSUFFICIENT_CLIP_DURATION", report)
        self.assertIn("HDR-to-SDR preview candidate", report)
        del data["streams"][0]["nb_frames"]
        self.assertIn(
            "FULL_CLIP_FRAME_COUNT_LIMIT_OR_UNKNOWN", describe_metadata(data, 0, phone_preview=True)
        )
