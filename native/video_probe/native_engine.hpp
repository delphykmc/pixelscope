#pragma once
#include "engine_state.hpp"
#include "open_cancel.hpp"
#include <array>
#include <cstdint>
#include <memory>
#include <string>
#include <vector>

namespace pixelscope::video {
enum class DecodeMode { software, hardware, render };
struct EngineOptions {
    std::vector<std::wstring> inputs;
    DecodeMode mode=DecodeMode::render;
    int index_seconds=10; // zero: bounded full clip, single progressive source only
    unsigned cache_mib=128;
    bool preview=false;
    bool phone_compare=false; // ordinal comparison with shortest playable source
    bool progressive=false; // positive prefix: seed then grow; full clip: seal at EOF
    const std::atomic<bool>* open_cancel=nullptr; // borrowed for synchronous open only
    bool idle_index=false; // opt-in paused-only contiguous decoder warmup
    bool local_proof_playback=false; // opt-in local proof for full clip / phone ordinal comparison
    bool cold_seek_fast_preview=false; // C++ opt-in: provisional, never a verified ordinal
    bool cold_seek_shadow=false; // diagnostic C++ only: no provisional publication
    unsigned cold_seek_packet_cap=256; // diagnostic budget, 1..256
    std::vector<int32_t> frame_offsets; // empty: original open; aligned: 2–4 SDR CFR, reference 0
};
struct EngineSnapshot {
    EngineState state=EngineState::closed;
    std::optional<std::size_t> position;
    bool locally_verified_position=false; // accepted local proof, not global prefix
    std::size_t locally_verified_sets=0;
    std::optional<std::size_t> provisional_position; // displayed candidate; position stays last verified
    std::optional<std::size_t> target;
    std::size_t indexed_sets=0, expected_sets=0, container_sets=0;
    unsigned width=0,height=0;
    double fps=0;
    std::uint64_t generation=0,accepted=0,play_sets=0,play_accepted=0,play_presented=0,play_dropped=0,queue_peak_sets=0;
    double play_wall_s=0;
    uint64_t indexed_gap_reads=0,origin_reopens=0,origin_seals=0;
    std::string error;
    bool renderer_attached=false;
    bool idle_index_pending=false; // C++ owner snapshot only, not a C ABI layout change
    unsigned aligned_count=0;
    std::array<uint64_t,4> aligned_start{};
    std::array<double,4> aligned_seed_seconds{};
};
struct ProbeAccess;
// C++17 source-level API, Windows only. Construct, call and destroy on one
// host/render thread. Open/index is synchronous; decoder requests run on the
// single worker. The caller owns the HWND and its message pump. Close joins
// worker before releasing renderer/decoder resources.
class NativeEngine {
    struct Impl;
    std::unique_ptr<Impl> impl_;
    friend struct ProbeAccess;
public:
    NativeEngine();
    ~NativeEngine() noexcept;
    NativeEngine(const NativeEngine&)=delete;
    NativeEngine& operator=(const NativeEngine&)=delete;
    NativeEngine(NativeEngine&&)=delete;
    NativeEngine& operator=(NativeEngine&&)=delete;
    void open(const EngineOptions&);
    void attach_renderer(void* hwnd); // borrowed HWND, valid until close()
    void seek(std::size_t ordinal);   // latest request wins; results via tick()
    void play();                      // resumes after last committed frame; restart at end
    void pause();                     // cancels outstanding work, preserves position
    void stop();                      // resets logical position and cache; keeps open index
    void close();                     // idempotent; releases all owned resources
    double tick();                    // service one result; suggested wait seconds [0,.01]
    EngineSnapshot snapshot() const;
    std::string diagnostics_json() const; // no stdout side effects
};
}
