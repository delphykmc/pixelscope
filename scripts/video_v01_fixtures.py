"""Synthetic video truth and reproducible fixture generation (FFmpeg build-time only)."""

from __future__ import annotations

import argparse
import subprocess
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

FRAME_COUNT = 48
WIDTH = 320
HEIGHT = 240
FPS = 24
FIXTURE_DIR = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "video_v01"
# Fixed GOP of 24, two B-frames for H.264, and no scene-cut keyframes.
ENCODERS = {
    "h264": (
        "h264_long_gop.mp4",
        [
            "-c:v",
            "libx264",
            "-g",
            "24",
            "-bf",
            "2",
            "-x264-params",
            "scenecut=0:b-adapt=0",
            "-pix_fmt",
            "yuv420p",
        ],
    ),
    "mpeg4": ("mpeg4.mp4", ["-c:v", "mpeg4", "-g", "24", "-bf", "2", "-q:v", "3"]),
    "mjpeg": ("mjpeg.avi", ["-c:v", "mjpeg", "-q:v", "3"]),
}


def truth_rgb(index: int, width: int = WIDTH, height: int = HEIGHT) -> NDArray[np.uint8]:
    """Six high-contrast bits and RGB palette with ample codec margins."""
    if not 0 <= index < 64 or width % 8 or height % 4:
        raise ValueError("Unsupported synthetic frame index/geometry")
    frame = np.full((height, width, 3), 48, dtype=np.uint8)
    for bit in range(6):
        value = 232 if index & (1 << bit) else 20
        frame[: height // 2, bit * width // 8 : (bit + 1) * width // 8] = value
    for channel in range(3):
        x = channel * width // 4
        frame[height // 2 :, x : x + width // 4] = 16
        frame[height // 2 :, x : x + width // 4, channel] = 240
    return frame


def verify_truth(rgb: NDArray[np.uint8], index: int, width: int, height: int) -> bool:
    if rgb.shape != (height, width, 3) or rgb.dtype != np.uint8:
        return False
    for bit in range(6):
        center_x = (2 * bit + 1) * width // 16
        patch = rgb[height // 8 : 3 * height // 8, center_x - 4 : center_x + 4]
        expected = bool(index & (1 << bit))
        value = float(patch.mean())
        if (expected and value < 170) or (not expected and value > 80):
            return False
    for channel in range(3):
        center_x = (2 * channel + 1) * width // 8
        means = rgb[5 * height // 8 : 7 * height // 8, center_x - 4 : center_x + 4].mean(
            axis=(0, 1)
        )
        if means[channel] < 160 or any(means[c] > 90 for c in range(3) if c != channel):
            return False
    return True


def generate(output_dir: Path, ffmpeg: str) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    payload = b"".join(truth_rgb(i).tobytes() for i in range(FRAME_COUNT))
    for filename, options in ENCODERS.values():
        subprocess.run(
            [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "rgb24",
                "-s",
                f"{WIDTH}x{HEIGHT}",
                "-r",
                str(FPS),
                "-i",
                "pipe:0",
                "-an",
                "-threads",
                "1",
                *options,
                str(output_dir / filename),
            ],
            input=payload,
            check=True,
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--ffmpeg", default="ffmpeg")
    args = parser.parse_args()
    generate(args.output_dir, args.ffmpeg)


if __name__ == "__main__":
    main()
