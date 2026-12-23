# V01 synthetic video fixtures

These tiny clips are generated entirely from synthetic numeric RGB arrays.
No camera content, third-party media, or encoder executable is included.
All clips contain 48 frames at nominal 24 FPS, 320×240, with six frame-index
bits and independent red/green/blue patches. Verified with FFmpeg/ffprobe
7.1.6: H.264 has GOP 24 with two B-frames; MPEG-4 Part 2 has B-frames;
MJPEG uses intra frames. They are decoder fixtures, not quality references
for native YUV, transfer characteristics or colorimetry.

| Clip | SHA-256 |
|---|---|
| h264_long_gop.mp4 | 5f7a028a2a2c06b00c8ab240b6f4551b51c0faef5bee7e7a8280d80410fca681 |
| mpeg4.mp4 | 1a5ef19137c23b745b1d72df33fb7615c1199ab2c039d144664666222160f09b |
| mjpeg.avi | 2fa764e1e1e765a13b6039d6f513da8697f0272930459513756c3e6d8755f995 |

To regenerate **into a separate directory** with FFmpeg (with libx264):

```powershell
python -m scripts.video_v01_fixtures --output-dir temp/regenerated-v01
```

Encoded bytes may differ by encoder build. Frame truth is independent of
encoded bytes; the probe validates frame order/patches then byte-identical
decoded candidates against sequential decode on the same backend. Tests
consume the committed files, so no FFmpeg CLI, encoder or network is
needed to test the three codecs on Windows.
