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

### V02g11 — owner seek continuity and fast full-clip candidate (unqualified)

Owner V02g9 evidence (branch 780a1837, artifact 49ee58fb, bridge d85eb16c):
static CRT and Galaxy M2(1) full-clip EOF passed; randomized HW seeks with
play/pause can fault at NAV_SEEK_DISCONTINUITY / NAV_SEEK_OVERSHOT_OR_UNINDEXED.
Full OPEN measured 8.8–9.0 s for 65 s SDR and 2.6 s for M2(1).

This candidate shares exact ordinal resolution for both native index paths.
A bounded short forward continuation is attempted only with a known physical
decoder cursor; a navigation mismatch invalidates it and retries a keyframe
seek, then earliest indexed DTS replay. No approximate frame substitution;
SW luma identity remains required, HW verifies exact indexed PTS but performs
no GPU readback. A stale generation cannot publish a frame. If bounded recovery
cannot hit the exact target, the error remains fatal. Last-frame play restarting
at zero remains intentional; all other accepted PLAY positions must advance.

For seekable MOV/MP4 with a complete, unique-position, strictly increasing
DTS public index, estimate playable frames by excluding AVINDEX_DISCARD_FRAME.
Require known container bound, positive edited stream duration and <=2 excluded
samples. This is an edit-aware *prediction*, not decoded PTS or confirmed
frame count. OPEN verifies one seed; the existing bounded worker extends
the actual PTS index on demand. A newly indexed final row becomes visible only
after actual decoder EOF and the existing edit-duration checks. When the
decoder diverges from the predicted count, fail clearly instead of inventing
or silently dropping frames. Incomplete/ambiguous indexes fall back to V02g8
eager actual EOF. No change to the positive-prefix multi-stream count contract.
No independent background decoder, GPU readback or persistent index is added.
Far unindexed seeks may still index sequentially; recovery from an open-GOP
landing may decode from the beginning. No performance improvement is claimed
until the owner measures real clips.

Synthetic seek regression: `fixtures/hevc_b_edit.mp4` generated from FFmpeg
`testsrc2=size=128x72:rate=30`, 96 frames, libx265, 3 B-frames, open GOP,
24-frame GOP, yuv420p BT.709; the single edit-list duration and movie/track
duration are shortened to 3166 ms (original 3200 ms), preserving all 96
sample-table entries and the original nonzero edit media time. Local ffprobe
7.1.6 reports 95 decoded frames, two reordered frames and HEVC. The checked-in
synthetic fixture avoids requiring an HEVC encoder in the LGPL Windows SDK.
Windows SW smoke validates 3 fixed seeds × 100 seeks across local, far and
last frames with randomized play/pause; HW owner can run the same script on
the actual Galaxy clip with `--mode hw` and without `--fixture`.

Candidate publication is source-qualified under
`phone-candidates/<source_commit>/` on the dedicated artifact branch. It never
overwrites a previously published source candidate; the Python host must
separately pin the exact artifact commit and bridge SHA256 after verification.
EOF may be unconfirmed until the last ordinal is indexed. No merge before
owner Windows HW/Render checks and regression measurements.


### V03c4g provisional seek opt-in (unqualified)

`pv_submit_open_fast_preview(session, options, request_id)` is additive:
single progressive full-clip OPEN only, without alignment offsets.
All ordinary admission, lifecycle and fallback rules still apply.
`pv_get_status_with_preview(session, status, has_preview, ordinal)`
reports the ordinary verified v1 status and separate display ordinal
atomically. The marker is zero or one; zero implies ordinal zero.
The provisional frame is not counted as verified or indexed; its
ordinal can lie beyond the contiguous decoded prefix. The existing
`pv_get_status` never substitutes it for the verified position.
Successful seek dispatch alone still does not imply presentation.
PLAY at a displayed preview revalidates the prefix before verified
playback; STOP, CLOSE and shutdown clear the preview. Consumers must
probe both new symbols before explicit opt-in. Existing v1 callers
need not change. SW smoke does not qualify HW/D3D11 presentation.

### V03d5 owner seek recovery follow-up

Four phone sources can fail after pause, verify-seek, resume and a second
seek. The earliest indexed DTS is not a guarantee of a fresh MOV demux
origin. For locked Full clip/Phone comparison inputs only, when existing
continuation and timestamp seek/replay strategies cannot resolve the exact
target, perform one fresh demux/codec OPEN on the same worker and D3D11
device. Revalidate original file identity, stream codec/size/time base,
and the actual contiguous indexed output from ordinal zero. Check every
replayed PTS and SW luma during cold OPEN recovery. Decoder receive/send
errors can enter the same bounded ladder; metadata/format validation
remains fatal. Retain bounded work, generation cancellation, and faults
on irreconcilable evidence. Do not substitute nearest frames. A failure
includes source (one-based), target ordinal and expected/observed PTS.
The `origin_reopens` diagnostic counts this last-resort path; it is not
a throughput optimization. Resource rejection discards optional local
candidate lanes rather than retaining unrelated secondary codecs.

Mixed unequal four-source SW regression repeats play/pause/seek/verify/
resume and injects timestamp-seek rejection to exercise the fresh OPEN
fallback. The synthetic test does not establish the exact owner GPU
failure mechanism; real HDR/HW owner revalidation remains required.

### V03d5 indexed-read / origin separation

Owner four-phone PLAY resume reported NAV_SEEK_DISCONTINUITY with equal
expected and actual target PTS. A verified indexed target is not an
index-extension request: forward gaps of known ordinals in its decode
path revoke origin provenance, but a matching target with existing
metadata/SW luma proof is valid. Unknown PTS, duplicate/backwards
ordinals and overshoots are never accepted. Strict extension still
requires previous contiguous origin rows and actual limiting EOF.
On all-intact Phone comparison origin cursors, inability to use a
secondary decoder triggers a one-time remaining-range seal before
destructive primary indexed navigation, not another origin replay.
Complete row commit remains atomic across cancellation. This is a
resource-constrained stability policy; seek latency can increase once.
