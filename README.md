# Native video probe — temporary owner-test distribution

This branch is a CI-managed, download-only destination. Never merge it into any source branch. The source of truth is `video/v02d-native-probe` (PR #268). No production release; no FFmpeg binaries. After a successful Windows build and smoke tests, CI publishes `pixelscope-video-probe-latest.zip` and `build-info.json` with source SHA and ZIP checksum. Follow organizational download/execution policies. Real GPU/4K acceptance is separate.
