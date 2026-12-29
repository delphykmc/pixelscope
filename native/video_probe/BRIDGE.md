# V02d-11 — native host bridge (PoC)

Windows x64 C ABI v1 exposes the existing native engine through pixelscope_video_bridge.dll. The independent pixelscope_bridge_probe.exe is a host, not a new decoder or a Python UI integration.

- Each session owns one dedicated engine thread. D3D11, DXGI, decoding orchestration and engine lifecycle stay on that thread; the calling host owns and pumps its HWND until CLOSE completes or STOPPED is reported.
- Calls copy inputs and return without waiting for index/seek/GPU work. Fixed-width integers, exact struct sizes and ABI version are validated (see video_bridge.h). No STL, engine pointer or allocated string is passed through the ABI. Windows x64 only.
- Up to 8 queued commands and 16 outstanding requests including unread completions. PV_BUSY means retry after polling; no silent completion loss. Adjacent pending seek requests coalesce, with an explicit SUPERSEDED completion for the replaced request. Lifecycle commands are never coalesced.
- Command completion means dispatch finished; successful seek dispatch does not imply a displayed frame. Check state, position, generation and accepted counters in pv_get_status. play_wall_s accumulates finished playback segments, not live elapsed time. Completion order may differ from request order; use request IDs.
- Shutdown is cooperative and nonblocking to the caller. Queued commands receive CANCELLED, an executing command may finish, and STOPPED means actual engine destruction. V02d-12 requests cooperative cancellation between safe index checkpoints; blocking demux/driver operations are not forcibly interrupted. Drain completions before destroying; do not access a destroyed handle or unload the DLL while a session exists. The host must keep the borrowed HWND valid through shutdown.
- Scope: CFR SDR same-size inputs, 1–4 streams, existing 128 MiB bounded navigation cache and depth 2 playback. No production UI, Python package dependency, A/B, IQA, Handoff or cross-platform ABI.

## Owner test

On the existing artifacts/native-video-nstream-probe branch, pull the latest verified build (build-info.json identifies the source SHA). Use the same locked FFmpeg archive and cache as the preceding probe.

```powershell
git pull --ff-only
$v = 'E:\git\pixelscope_debug\probe-4k30.mp4'
.\run-bridge-probe.ps1 -Videos @($v,$v,$v,$v) -Seconds 60 -Mode render
.\run-bridge-probe.ps1 -Videos @($v,$v,$v,$v) -Seconds 60 -Mode render -Preview
```

The host exercises invalid open, close, path-copy ownership, seek burst, pause/stop, complete timed playback, reopen and shutdown during active work. Multiple index passes are expected; a watchdog terminates a hung diagnostic process after 4 × requested seconds + 180 seconds (not an engine cancellation guarantee). Share bridge-benchmark-*.json only, or the two console summary lines. Native 4K60 acceptance at exactly 30 fps requires 1800 sets (29.97 fps follows the existing indexed-prefix contract), zero drops, present rate near 30, depth <=2 and playback_target_met=true. The preview mode is not the native 4K target. Software decode has no GPU presentation target.

For developers with the FFmpeg SDK and Visual Studio:
```powershell
cmake -S native/video_probe -B temp/video-probe-build -A x64 "-DFFMPEG_ROOT=$ff" -DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded
cmake --build temp/video-probe-build --config Release
ctest --test-dir temp/video-probe-build -C Release --output-on-failure
```
The CI also executes a standalone standard-library ctypes smoke against the actual DLL, using a short software-decode fixture. No installed Python UI is involved. GPU/4K acceptance remains a real Windows owner gate.


### V02d-13 additive progressive OPEN

ABI v1 layout and `pv_submit_open` eager semantics are unchanged.
`pv_submit_open_progressive(session, options, request_id)` uses the same
options/admission rules, but OPEN completes after one verified synchronized set.
`pv_status.indexed_sets` is the actual contiguous decoded prefix;
`pv_get_expected_sets(session, &sets)` returns the requested set count
(0 when closed/stopped). Ordinal bounds use expected count, not prefix length.
Unverified seek targets extend the index sequentially; late invalid timing or
format faults before accepting an invalid set. No estimated frame substitution.
The caller should continue polling as usual. See QT_HOST.md for startup scope.


### Full clip decoded EOF count (V02g8 candidate)

Full clip (index_seconds=0, single progressive source) now performs a
cancel-checkpointed decode/index pass to actual EOF before publishing READY.
Container AVStream.nb_frames is a positive <=18,000 upper bound; the
actual nonzero decoded count sets the immutable expected ordinal count.
An overrun or shortfall greater than two is a fault. A shortfall of one or
two is accepted only with a known stream duration and last presentation
inside the declared duration (5 ms endpoint rounding allowance in both
directions, not a nominal-frame-sized gap); no fabricated frames or silent truncation. The final hold is
clamped to the edited duration for a tolerated shortfall. A shortfall is
not by itself proof of an MP4 edit list, so report both counts, not a
definitive diagnosis. No frame pixels retained during counting; the first
play/seek decodes again from the verified PTS. Full-clip OPEN may take
longer; positive prefix OPEN still seeds one row, and SDR 1–4 stream
performance contracts are unchanged. Additive pv_get_container_sets()
returns the original bound for full clip, zero otherwise; ABI v1 layouts
unchanged. Existing pv_get_expected_sets() returns the playable count.
