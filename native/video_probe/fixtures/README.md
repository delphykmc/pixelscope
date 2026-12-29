# Synthetic native video timing fixture

The H.264 clip is copied byte-for-byte from the public synthetic fixture in
the [V01 baseline](https://github.com/delphykmc/pixelscope/blob/aca5e5a8ae947f9b371175759228abdb5af884ed/tests/fixtures/video_v01/README.md).
It contains 48 frames, 320×240, nominal 24 fps, GOP 24 with two B-frames,
generated entirely from numeric RGB arrays. It is not camera content or a
quality reference. SHA-256:
`5f7a028a2a2c06b00c8ab240b6f4551b51c0faef5bee7e7a8280d80410fca681`.
The native CI stream-copies/retimes it to 30 fps, as in the qualified probe.
No Python player or other V01/V02 fixture is required.
