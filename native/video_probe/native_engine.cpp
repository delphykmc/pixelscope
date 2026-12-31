#if defined(_MSC_VER) && defined(_DLL)
#error "Native video engine and bridge require the static MSVC CRT (/MT or /MTd)"
#endif
#include "native_engine.hpp"
#include "native_engine_probe_access.hpp"
#include "nstream_renderer.hpp"
#include "hdr_renderer.hpp"
#include "phone_comparison.hpp"
#include "session_state.hpp"
#include "progressive_index.hpp"
#include "source_file_identity.hpp"
#include "local_proof_index.hpp"
#include "alignment.hpp"
#include "cold_seek_candidate.hpp"
extern "C" {
#include <libavutil/sha.h>
#include <libavutil/mem.h>
}
#include <d3d11_4.h>
#include <dxgi1_4.h>
#include <thread>
#include <atomic>
#include <optional>
#include <limits>
#include <sstream>
#include <exception>
#include <utility>

namespace pixelscope::video {
namespace {
using FrameRef=std::unique_ptr<AVFrame,FrameDelete>;
struct NavInput {
    Diagnostics diag;
    probe::FrameIndex index;
    std::vector<uint64_t> luma;
};
struct FrameSet {
    std::vector<FrameRef> frames;
    uint64_t bytes=0;
};
struct NeedOriginSeal {}; // worker-only control flow, never a user error
struct NavResult {
    probe::NavRequest request;
    std::shared_ptr<const FrameSet> set;
    bool cache_hit=false;
    std::string error;
    int input=-1;
    uint64_t decoded=0,origin_replayed=0;
    double service_ms=0;
    bool shadow_attempted=false,shadow_matched=false,provisional=false,candidate_continuation=false,locally_verified=false;
    std::optional<probe::IndexedSample> candidate_sample;
    size_t shadow_packets=0;
    double shadow_ms=0;
    std::string shadow_reason;
};
struct NavReport {
    std::vector<NavInput> inputs;
    std::vector<double> latency,forward,backward,jump,cached,uncached;
    bool playback=false,play_complete=false,play_target=false,resume_verified=false;
    unsigned lifecycle_cycles=0,lifecycle_rejections=0;
    bool lifecycle=false,lifecycle_verified=false,failed_open_recovered=false,close_inflight_verified=false;
    double lifecycle_stop_max_ms=0,lifecycle_close_max_ms=0;
    unsigned cache_mib=128,queue_depth=2;
    uint64_t cache_hits=0,cache_peak_bytes=0,cache_evictions=0,queue_peak=0,queue_full_waits=0;
    uint64_t play_sets=0,play_accepted=0,play_presented=0,play_dropped=0,play_empty_waits=0;
    double play_wall=0,play_prefill_ms=0,play_first_accept_ms=0,play_first_present_ms=0;
    std::vector<size_t> accepted_ordinals;
    std::string mode="unknown",stage="arguments",error;
    bool completed=false,interactive=false,preview=false,progressive=false;
    int requested_seconds=10,active_input=-1;
    size_t indexed=0,container_sets=0,playable_sets=0,requests=0,accepted=0,stale_results=0,sw_luma_checks=0,accepted_present=0;
    uint64_t navigation_codec_opens=0,navigation_fallbacks=0,navigation_reads=0,origin_replay_work=0,origin_reopens=0,origin_seals=0,indexed_gap_reads=0;
    uint64_t decode_work=0,idle_rows=0,idle_decode_work=0,idle_failures=0,idle_preempted_rows=0,idle_play_rows=0;
    bool inflight_cancel_verified=false;
    uint64_t shadow_attempts=0,shadow_matches=0,shadow_fallbacks=0,shadow_packets=0;
    uint64_t local_proof_accepted=0,local_proof_fallbacks=0,local_proof_continuations=0;
    uint64_t cold_preview_attempts=0,cold_preview_accepted=0,cold_preview_fallbacks=0,cold_preview_packets=0,cold_preview_presented=0,cold_preview_continuations=0;
    double cold_preview_ms=0;
    std::string cold_preview_reason;
    double shadow_ms=0;
    std::string shadow_reason;
    double index_ms=0;
    std::string json() const {
        std::ostringstream out;
        auto sorted=latency;std::sort(sorted.begin(),sorted.end());
        auto q=[&](double p){return sorted.empty()?0.0:sorted[static_cast<size_t>(std::ceil(p*sorted.size()))-1];};
        out<<std::boolalpha<<std::fixed<<std::setprecision(4)<<"{\"schema\":1,\"mode\":";Diagnostics::string(mode,out);
        out<<",\"stage\":";Diagnostics::string(stage,out);
        auto timing=[&](const char* name,const std::vector<double>& values){
            auto a=values;std::sort(a.begin(),a.end());
            auto at=[&](double p){return a.empty()?0.0:a[static_cast<size_t>(std::ceil(p*a.size()))-1];};
            out<<",\"" << name << "\":{\"count\":"<<a.size()<<",\"p50_ms\":"<<at(.5)<<",\"p95_ms\":"<<at(.95)<<",\"p99_ms\":"<<at(.99)<<",\"max_ms\":"<<at(1)<<'}';
        };
        timing("forward_step",forward);timing("backward_step",backward);timing("jump",jump);
        timing("cache_hit_latency",cached);timing("cache_miss_latency",uncached);
        out<<",\"playback\":"<<playback<<",\"play_completed\":"<<play_complete
                 <<",\"playback_target_applicable\":"<<(playback&&mode=="render"&&!preview&&requested_seconds>=60&&!inputs.empty()&&inputs[0].diag.width==3840&&inputs[0].diag.height==2160)
                 <<",\"playback_target_met\":"<<play_target<<",\"cache_budget_mib\":"<<cache_mib
                 <<",\"cache_hits\":"<<cache_hits<<",\"cache_peak_bytes\":"<<cache_peak_bytes
                 <<",\"cache_evictions\":"<<cache_evictions<<",\"queue_depth\":"<<queue_depth
                 <<",\"queue_peak_sets\":"<<queue_peak<<",\"producer_full_waits\":"<<queue_full_waits
                 <<",\"resume_verified\":"<<resume_verified<<",\"play_sets\":"<<play_sets<<",\"play_accepted\":"<<play_accepted<<",\"play_presented\":"<<play_presented
                 <<",\"play_dropped\":"<<play_dropped<<",\"play_empty_waits\":"<<play_empty_waits
                 <<",\"play_wall_s\":"<<play_wall<<",\"play_present_fps\":"<<(play_wall>0?play_presented/play_wall:0)
                 <<",\"play_prefill_ms\":"<<play_prefill_ms
                 <<",\"play_first_accept_ms\":"<<play_first_accept_ms
                 <<",\"play_first_present_ms\":"<<play_first_present_ms;
        out<<",\"lifecycle\":"<<lifecycle<<",\"lifecycle_verified\":"<<lifecycle_verified
                 <<",\"lifecycle_cycles\":"<<lifecycle_cycles<<",\"lifecycle_rejections\":"<<lifecycle_rejections
                 <<",\"failed_open_recovered\":"<<failed_open_recovered<<",\"close_inflight_verified\":"<<close_inflight_verified
                 <<",\"lifecycle_stop_max_ms\":"<<lifecycle_stop_max_ms<<",\"lifecycle_close_max_ms\":"<<lifecycle_close_max_ms
                 <<",\"completed\":"<<completed<<",\"interactive\":"<<interactive<<",\"preview\":"<<preview
                 <<",\"stream_count\":"<<inputs.size()<<",\"index_seconds\":"<<requested_seconds<<",\"indexed_sets\":"<<indexed
                 <<",\"container_sets\":"<<container_sets<<",\"playable_sets\":"<<playable_sets
                 <<",\"progressive\":"<<progressive<<",\"index_ms\":"<<index_ms<<",\"requests\":"<<requests<<",\"accepted\":"<<accepted
                 <<",\"present_accepted\":"<<accepted_present<<",\"stale_results\":"<<stale_results
                 <<",\"inflight_cancel_verified\":"<<inflight_cancel_verified
                 <<",\"sw_luma_checks\":"<<sw_luma_checks<<",\"request_decode_work\":"<<decode_work
                 <<",\"local_proof_accepted\":"<<local_proof_accepted<<",\"local_proof_fallbacks\":"<<local_proof_fallbacks<<",\"local_proof_continuations\":"<<local_proof_continuations
                 <<",\"cold_preview_attempts\":"<<cold_preview_attempts<<",\"cold_preview_accepted\":"<<cold_preview_accepted
                 <<",\"cold_preview_fallbacks\":"<<cold_preview_fallbacks<<",\"cold_preview_packets\":"<<cold_preview_packets
                 <<",\"cold_preview_presented\":"<<cold_preview_presented<<",\"cold_preview_continuations\":"<<cold_preview_continuations
                 <<",\"cold_preview_ms\":"<<cold_preview_ms
                 <<",\"cold_preview_reason\":";
        Diagnostics::string(cold_preview_reason,out);
        out<<",\"cold_shadow_attempts\":"<<shadow_attempts<<",\"cold_shadow_matches\":"<<shadow_matches
                 <<",\"cold_shadow_fallbacks\":"<<shadow_fallbacks<<",\"cold_shadow_packets\":"<<shadow_packets
                 <<",\"cold_shadow_ms\":"<<shadow_ms<<",\"cold_shadow_reason\":";
        Diagnostics::string(shadow_reason,out);
        out<<",\"navigation_codec_opens\":"<<navigation_codec_opens
           <<",\"navigation_cursor_reads\":"<<navigation_reads
           <<",\"navigation_cursor_fallbacks\":"<<navigation_fallbacks
           <<",\"origin_replay_work\":"<<origin_replay_work<<",\"origin_reopens\":"<<origin_reopens<<",\"origin_seals\":"<<origin_seals
           <<",\"indexed_gap_reads\":"<<indexed_gap_reads;
        out<<",\"idle_index_rows\":"<<idle_rows<<",\"idle_index_decode_work\":"<<idle_decode_work
                 <<",\"idle_play_rows\":"<<idle_play_rows<<",\"idle_index_failures\":"<<idle_failures<<",\"idle_preempted_rows\":"<<idle_preempted_rows
                 <<",\"latency_samples\":"<<latency.size()<<",\"seek_latency_p50_ms\":"<<q(.5)
                 <<",\"seek_latency_p95_ms\":"<<q(.95)<<",\"seek_latency_p99_ms\":"<<q(.99)<<",\"seek_latency_max_ms\":"<<q(1)
                 <<",\"active_input_index\":"<<active_input<<",\"rejected_reasons\":[";
        if(!error.empty())Diagnostics::string(error,out);
        out<<"],\"accepted_ordinals\":[";
        for(size_t i=0;i<accepted_ordinals.size();++i){if(i)out<<',';out<<accepted_ordinals[i];}
        out<<"],\"inputs\":[";
        for(size_t i=0;i<inputs.size();++i){
            if(i)out<<',';const auto& in=inputs[i];
            out<<"{\"index\":"<<i<<",\"indexed_frames\":"<<(progressive?indexed:in.index.size())<<",\"width\":"<<in.diag.width<<",\"height\":"<<in.diag.height;
            out<<",\"nominal_fps\":"<<(std::isfinite(in.diag.fps)?in.diag.fps:0);
            in.diag.fields(out);out<<'}';
        }
        out<<"]}\n";return out.str();
    }
};
static int64_t checked_pts(AVFrame* f,const Diagnostics& d){
    require(f,"NAV_EARLY_EOF");require(f->width==d.width&&f->height==d.height,"NAV_SIZE_CHANGED");
    require(!(f->flags&AV_FRAME_FLAG_INTERLACED),"NAV_INTERLACED");
    require(f->best_effort_timestamp!=AV_NOPTS_VALUE,"NAV_MISSING_PTS");
    return f->best_effort_timestamp;
}
// SW fixture proof of visible 8/10-bit luma identity only; no GPU readback.
static uint64_t luma_hash(AVFrame* f){
    const int bytes=f->format==AV_PIX_FMT_YUV420P10LE?2:1;
    require((f->format==AV_PIX_FMT_YUV420P||f->format==AV_PIX_FMT_YUV420P10LE)&&f->data[0]&&
            std::abs(static_cast<int64_t>(f->linesize[0]))>=f->width*bytes,"NAV_SW_LUMA_UNSUPPORTED");
    uint64_t h=14695981039346656037ull;
    for(int y=0;y<f->height;++y){
        const auto* row=f->data[0]+static_cast<ptrdiff_t>(y)*f->linesize[0];
        for(int x=0;x<f->width*bytes;++x){h^=row[x];h*=1099511628211ull;}
    }
    return h;
}
static uint64_t frame_bytes(AVFrame* f,bool hw){
    if(hw){
        auto* tex=reinterpret_cast<ID3D11Texture2D*>(f->data[0]);require(tex,"NAV_CACHE_TEXTURE");
        D3D11_TEXTURE2D_DESC d{};tex->GetDesc(&d);
        const uint64_t pixels=uint64_t(d.Width)*d.Height;
        if(d.Format==DXGI_FORMAT_NV12)return (pixels*3+1)/2;
        if(d.Format==DXGI_FORMAT_P010)return pixels*3;
        return 0; // do not cache unknown surface formats
    }
    uint64_t bytes=0;
    for(int i=0;i<3;++i)bytes+=uint64_t(std::abs(int64_t(f->linesize[i])))*(i?(f->height+1)/2:f->height);
    return bytes;
}

// Diagnostic-only active plane bytes: compare same decoder mode and format.
// HW uses one explicit download per target, never in normal playback.
struct ShadowEvidence {
    std::array<uint8_t,32> digest{};
    std::array<int,8> info{};
    int64_t pts=AV_NOPTS_VALUE;
    bool operator==(const ShadowEvidence& rhs)const{return digest==rhs.digest&&info==rhs.info&&pts==rhs.pts;}
};
static ShadowEvidence shadow_evidence(AVFrame* source,bool hw){
    require(source&&source->best_effort_timestamp!=AV_NOPTS_VALUE&&source->decode_error_flags==0&&!(source->flags&AV_FRAME_FLAG_CORRUPT),"COLD_DECODE_ERROR");
    FrameRef cpu;
    AVFrame* f=source;
    if(hw){
        cpu.reset(av_frame_alloc());require(bool(cpu),"COLD_FRAME_ALLOC");
        require(av_hwframe_transfer_data(cpu.get(),source,0)>=0,"COLD_HW_TRANSFER");f=cpu.get();
    }
    const int w=source->width,h=source->height;
    require(w>0&&h>0&&f->width>=w&&f->height>=h,"COLD_FRAME_SIZE");
    const bool planar=f->format==AV_PIX_FMT_YUV420P||f->format==AV_PIX_FMT_YUV420P10LE;
    const bool semi=f->format==AV_PIX_FMT_NV12||f->format==AV_PIX_FMT_P010LE;
    require(planar||semi,"COLD_PIXEL_FORMAT");
    const int bytes=(f->format==AV_PIX_FMT_YUV420P10LE||f->format==AV_PIX_FMT_P010LE)?2:1;
    std::unique_ptr<AVSHA,decltype(&av_free)> sha(av_sha_alloc(),av_free);
    require(bool(sha)&&av_sha_init(sha.get(),256)==0,"COLD_HASH_INIT");
    for(int p=0;p<(planar?3:2);++p){
        const int row_bytes=(p?((w+1)/2)*(semi?2:1):w)*bytes;
        const int rows=p?(h+1)/2:h;
        require(f->data[p]&&std::abs(int64_t(f->linesize[p]))>=row_bytes,"COLD_FRAME_STRIDE");
        for(int y=0;y<rows;++y)av_sha_update(sha.get(),f->data[p]+static_cast<ptrdiff_t>(y)*f->linesize[p],static_cast<size_t>(row_bytes));
    }
    ShadowEvidence result;
    av_sha_final(sha.get(),result.digest.data());
    result.pts=source->best_effort_timestamp;
    result.info={w,h,f->format,source->color_trc,source->color_primaries,source->colorspace,source->color_range,source->chroma_location};
    return result;
}

} // namespace

struct NativeEngine::Impl {
    const std::thread::id owner=std::this_thread::get_id();
    EngineStateMachine state;
    NavReport r;
    bool diag_interactive=false,diag_playback=false;
    bool hw=false,render=false,pending=false,clock_started=false,full_clip=false,phone_compare=false,fast_full_clip=false,idle_index=false;
    size_t desired=0,range_end=0,play_start=0,total_sets=0;
    bool first_play_accept_pending=false;
    std::unique_ptr<probe::ProgressiveIndex> progressive;
    std::unique_ptr<probe::LocalProofIndex> local_proof;
    std::atomic<bool> local_proof_fault{false};
    bool shadow_enabled=false,fast_preview=false;
    std::optional<size_t> provisional_position;
    std::atomic<bool> verified_render_ready{false}, preview_render_disabled{false};
    std::optional<D3D11_TEXTURE2D_DESC> preview_seed_texture;
    struct FileGuard{
        HANDLE handle=INVALID_HANDLE_VALUE;
        mutable const char* failure="not_open";
        mutable DWORD error=0;
        UINT drive=DRIVE_UNKNOWN;
        ~FileGuard(){reset();}
        void reset(){if(handle!=INVALID_HANDLE_VALUE){CloseHandle(handle);handle=INVALID_HANDLE_VALUE;}}
        bool fail(const char* stage,DWORD code=0)const{failure=stage;error=code;return false;}
        bool open(const std::wstring& path,bool local_only=true){
            reset();failure="not_open";error=0;drive=DRIVE_UNKNOWN;
            std::error_code ec;
            const auto absolute=std::filesystem::absolute(std::filesystem::path(path),ec);
            if(ec)return fail("absolute",static_cast<DWORD>(ec.value()));
            const auto root=absolute.root_path();
            drive=GetDriveTypeW(root.c_str());
            // Fast navigation remains local-only. The verification handle
            // may be share-backed: UNC root_path() may contain only the
            // server, not the share, so the classifier cannot reject it.
            if(local_only&&drive!=DRIVE_FIXED&&drive!=DRIVE_REMOVABLE)return fail("drive");
            handle=CreateFileW(absolute.c_str(),GENERIC_READ,FILE_SHARE_READ,nullptr,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,nullptr);
            if(handle==INVALID_HANDLE_VALUE)return fail("open",GetLastError());
            SetLastError(ERROR_SUCCESS);
            if(GetFileType(handle)!=FILE_TYPE_DISK){const auto code=GetLastError();reset();return fail("file_type",code);}
            failure="ok";return true;
        }
        static probe::SourceFileIdentity identity(HANDLE value){
            probe::SourceFileIdentity result;
            FILE_ID_INFO full{};
            if(GetFileInformationByHandleEx(value,FileIdInfo,&full,sizeof(full))){
                probe::SourceFileId128 id;id.volume=full.VolumeSerialNumber;
                std::copy_n(full.FileId.Identifier,id.id.size(),id.id.begin());
                if(std::any_of(id.id.begin(),id.id.end(),[](uint8_t b){return b!=0;}))result.extended=id;
            }
            BY_HANDLE_FILE_INFORMATION legacy{};
            if(GetFileInformationByHandle(value,&legacy)&&(legacy.nFileIndexHigh||legacy.nFileIndexLow)){
                result.legacy=probe::SourceFileId64{legacy.dwVolumeSerialNumber,
                    (uint64_t(legacy.nFileIndexHigh)<<32)|legacy.nFileIndexLow};
            }
            return result;
        }
        bool same(const std::filesystem::path& path,bool local_only=true)const{
            if(handle==INVALID_HANDLE_VALUE)return false;
            FileGuard other;if(!other.open(path.wstring(),local_only))return fail(other.failure,other.error);
            const auto match=probe::compare_source_identity(identity(handle),identity(other.handle));
            if(match==probe::SourceIdentityMatch::unavailable)return fail("identity_unavailable");
            if(match==probe::SourceIdentityMatch::changed)return fail("identity_changed");
            LARGE_INTEGER a{},b{};FILETIME at{},bt{};
            if(!GetFileSizeEx(handle,&a)||!GetFileSizeEx(other.handle,&b)||
               !GetFileTime(handle,nullptr,nullptr,&at)||!GetFileTime(other.handle,nullptr,nullptr,&bt))
                return fail("metadata",GetLastError());
            if(a.QuadPart!=b.QuadPart||CompareFileTime(&at,&bt)!=0)return fail("metadata_changed");
            failure="ok";error=0;return true;
        }
        std::string diagnostic(size_t i,const char* phase)const{
            return "NAV_INDEX_SOURCE_LOCK src="+std::to_string(i+1)+" phase="+phase+
                " stage="+failure+" win32="+std::to_string(error)+" drive="+std::to_string(drive);
        }
        FileGuard()=default;
        FileGuard(const FileGuard&)=delete;
        FileGuard& operator=(const FileGuard&)=delete;
    } source_lock;
    struct LocalLane{
        std::optional<probe::mp4::Map> map;
        std::unique_ptr<probe::mp4::CandidateGuard> guard;
        std::optional<D3D11_TEXTURE2D_DESC> seed_texture;
    };
    std::vector<LocalLane> local_lanes;
    std::vector<std::vector<int64_t>> append_pts;
    bool local_eligible=false;
    std::string local_ineligible_reason;
    unsigned shadow_cap=256;
    std::optional<probe::mp4::Map> shadow_map;
    std::unique_ptr<probe::mp4::CandidateGuard> candidate_guard;
    std::filesystem::path shadow_path;
    uintmax_t shadow_size=0;
    std::filesystem::file_time_type shadow_stamp{};
    unsigned aligned_count=0;
    std::array<uint64_t,4> aligned_start{};
    std::array<double,4> aligned_seed_seconds{};
    uint64_t generation=0;
    Time issued=Clock::now(),epoch=issued,progress_at=issued;
    size_t progress_count=0;
    double first_time_base=0,period=0;
    std::vector<std::unique_ptr<Decoder>> dec;
    std::unique_ptr<NRenderer> renderer;
    std::unique_ptr<probe::hdr::Renderer> hdr_renderer;
    std::optional<probe::hdr::InputColor> hdr_color;
    std::optional<probe::hdr::FrameInfo> first_hdr;
    std::vector<probe::hdr::Source> phone_sources;
    std::vector<bool> phone_eof;
    bool origin_required()const{return fast_full_clip||phone_compare;}
    bool verify_end(size_t ordinal,size_t stream)const{
        return ordinal+1==total_sets&&(fast_full_clip||(phone_compare&&phone_eof.at(stream)));
    }
    bool renderer_attached()const{return bool(renderer)||bool(hdr_renderer);}
    std::unique_ptr<probe::SessionQueue<NavResult>> mailbox;
    std::unique_ptr<probe::FrameCache<FrameSet>> cache;
    std::vector<std::optional<size_t>> position;
    std::vector<uint8_t> from_origin;
    // Only the decode worker mutates these cursors. Keep the primary decoder
    // physically at the contiguous verified frontier while indexed reads use
    // a second, lazy decoder on the same D3D11 device.
    std::vector<std::wstring> input_paths;
    std::vector<std::unique_ptr<FileGuard>> navigation_locks, index_locks;
    std::vector<std::unique_ptr<Decoder>> navigation_dec;
    std::vector<std::optional<size_t>> navigation_position;
    std::vector<uint8_t> navigation_origin, navigation_disabled;
    std::atomic<uint64_t> navigation_codec_opens{0},navigation_fallbacks{0},navigation_reads{0},origin_reopens{0},origin_seals{0},indexed_gap_reads{0};
#ifdef PIXELSCOPE_RECOVERY_TEST_HOOKS
    std::atomic<bool> force_origin_reopen{false},deny_navigation_for_test{false},skip_indexed_for_test{false},skip_append_for_test{false};
    std::atomic<unsigned> append_eof_for_test{0};
    std::atomic<bool> append_fault_idle_only{false};
    bool force_reopen()const{return force_origin_reopen.load();}
    bool deny_navigation()const{return deny_navigation_for_test.load();}
    bool skip_indexed()const{return skip_indexed_for_test.load();}
    bool skip_append(bool index_only)const{return (!append_fault_idle_only.load()||index_only)&&skip_append_for_test.load();}
    unsigned append_eof(bool index_only)const{return (!append_fault_idle_only.load()||index_only)?append_eof_for_test.load():0;}
#else
    static constexpr bool force_reopen(){return false;}
    static constexpr bool deny_navigation(){return false;}
    static constexpr bool skip_indexed(){return false;}
    static constexpr bool skip_append(bool){return false;}
    static constexpr unsigned append_eof(bool){return 0;}
#endif
    std::atomic<bool> append_pts_fault{false};
    mutable std::mutex append_fault_mutex;
    std::string append_fault_reason;
    void remember_append_fault(const std::string& reason){
        std::lock_guard<std::mutex> lock(append_fault_mutex);
        if(!append_pts_fault.load()){append_fault_reason=reason;append_pts_fault.store(true);}
    }
    void check_append_fault()const{
        if(append_pts_fault.load()){
            std::lock_guard<std::mutex> lock(append_fault_mutex);
            throw std::runtime_error(append_fault_reason);
        }
    }
    std::atomic<uint64_t> worker_progress{0},idle_rows{0},idle_decode_work{0},idle_failures{0},idle_preempted_rows{0},idle_play_rows{0};
    uint64_t observed_worker_progress=0;
    std::atomic<bool> hold_after_decode{false},worker_failed{false};
    std::atomic<uint64_t> held_generation{0},held_idle_generation{0};
    std::atomic<bool> hold_idle_after_decode{false};
    std::atomic<size_t> idle_test_limit{0};
    std::thread worker;
    void check_owner()const{
        if(std::this_thread::get_id()!=owner)throw std::logic_error("ENGINE_WRONG_THREAD");
    }
    void require_render_ready()const{
        state.require_operational();
        check_append_fault();
        require(!local_proof_fault.load(),"LOCAL_PROOF_GLOBAL_MISMATCH");
        if(render&&!renderer_attached())throw std::logic_error("ENGINE_RENDERER_NOT_ATTACHED");
    }
    static void add(std::vector<double>& v,double ms){if(v.size()<4096)v.push_back(ms);}
    void collect_stats(){
        r.navigation_codec_opens=navigation_codec_opens.load();r.navigation_fallbacks=navigation_fallbacks.load();r.navigation_reads=navigation_reads.load();r.origin_reopens=origin_reopens.load();r.origin_seals=origin_seals.load();r.indexed_gap_reads=indexed_gap_reads.load();
        r.idle_rows=idle_rows.load();r.idle_decode_work=idle_decode_work.load();r.idle_failures=idle_failures.load();r.idle_preempted_rows=idle_preempted_rows.load();r.idle_play_rows=idle_play_rows.load();
        if(cache){r.cache_peak_bytes=cache->peak_bytes();r.cache_evictions=cache->evictions();}
        if(mailbox){r.queue_peak=mailbox->peak();r.queue_full_waits=mailbox->full_waits();}
    }
    void collect_progress(){
        if(!progressive)return;
        const auto count=progressive->size();
        if(full_clip&&count==total_sets)r.playable_sets=count;
        for(;r.indexed<count;++r.indexed)
            for(size_t i=0;i<r.inputs.size();++i)
                r.inputs[i].diag.observe(progressive->at(r.indexed,i).seconds);
    }
    bool request_live(){
        if(!progressive)return seconds(issued)<30;
        const auto count=progressive->size();
        const auto work=worker_progress.load();
        if(count!=progress_count||work!=observed_worker_progress){progress_count=count;observed_worker_progress=work;progress_at=Clock::now();}
        return seconds(progress_at)<30;
    }
    void finish_clock(){
        if(clock_started){r.play_wall+=seconds(epoch);clock_started=false;}
    }
    void cancel_work(){
        finish_clock();
        if(mailbox)generation=mailbox->cancel();
        pending=false;desired=state.position().value_or(0);
        hold_after_decode.store(false);
    }
    void mark_fault(const std::string& reason){
        r.error=reason;r.completed=false;cancel_work();state.fault();
    }
    // Always release resources, even if GPU drain reports device failure.
    void release(){
        finish_clock();
        if(mailbox)mailbox->stop();
        hold_after_decode.store(false);
        if(worker.joinable())worker.join();
        collect_stats();
        std::exception_ptr error;
        if(hw&&!dec.empty())try{drain_gpu(dec.front()->gpu());}catch(...){error=std::current_exception();}
        renderer.reset();hdr_renderer.reset();cache.reset();mailbox.reset();
        candidate_guard.reset();append_pts.clear();local_lanes.clear();local_eligible=false;local_ineligible_reason.clear();navigation_dec.clear();navigation_position.clear();navigation_origin.clear();navigation_disabled.clear();navigation_locks.clear();index_locks.clear();input_paths.clear();
        // Flip-model swap-chain destruction may be deferred by the immediate
        // context. Clear/flush after releasing views/chain, before reopening
        // the same borrowed HWND with a new device.
        if(hw&&!dec.empty()){
            auto* gpu=dec.front()->gpu();
            ContextLock lock(gpu);gpu->device_context->ClearState();gpu->device_context->Flush();
        }
        collect_progress();
        dec.clear();position.clear();from_origin.clear();progressive.reset();local_proof.reset();local_proof_fault.store(false);shadow_map.reset();shadow_path.clear();shadow_enabled=false;fast_preview=false;source_lock.reset();provisional_position.reset();preview_seed_texture.reset();hdr_color.reset();first_hdr.reset();phone_sources.clear();phone_eof.clear();total_sets=0;
        aligned_count=0;aligned_start={};aligned_seed_seconds={};
        pending=false;state.close();
        if(error)std::rethrow_exception(error);
    }
    void open_resources(const EngineOptions& opts){
        const auto& paths=opts.inputs;
        open_checkpoint(opts.open_cancel);
        r=NavReport{};r.interactive=diag_interactive;r.playback=diag_playback;
        r.requested_seconds=opts.index_seconds;r.cache_mib=opts.cache_mib;r.preview=opts.preview;r.progressive=opts.progressive;
        hw=opts.mode!=DecodeMode::software;render=opts.mode==DecodeMode::render;
        r.mode=render?"render":hw?"hw":"sw";r.stage="open";
        require(!paths.empty()&&paths.size()<=4,"NAV_STREAM_COUNT");
        phone_compare=opts.phone_compare;
        full_clip=opts.index_seconds==0&&!phone_compare;
        require(!phone_compare||(opts.progressive&&paths.size()>=2&&!opts.cold_seek_fast_preview&&
            !opts.cold_seek_shadow&&opts.frame_offsets.empty()),"PHONE_COMPARISON_SCOPE");
        idle_index=opts.idle_index&&opts.progressive;
        fast_preview=opts.cold_seek_fast_preview;
        require(!opts.local_proof_playback||(opts.progressive&&opts.idle_index&&(full_clip||phone_compare)&&!opts.cold_seek_shadow),
            "LOCAL_PROOF_SCOPE");
        local_proof_fault.store(false);
        provisional_position.reset();preview_seed_texture.reset();verified_render_ready.store(false);preview_render_disabled.store(false);
        require(!fast_preview||!opts.cold_seek_shadow,"COLD_MODE_CONFLICT");
        if(fast_preview){
            require(full_clip&&opts.progressive&&paths.size()==1,"COLD_PREVIEW_SCOPE");
            require(opts.cold_seek_packet_cap>0&&opts.cold_seek_packet_cap<=256,"COLD_PREVIEW_BUDGET");
            // A writer or replaceable source is ineligible, not a failed open.
            if(!source_lock.open(paths[0]))r.cold_preview_reason="COLD_SOURCE_LOCK_UNAVAILABLE";
        }
        idle_rows.store(0);idle_decode_work.store(0);idle_failures.store(0);idle_preempted_rows.store(0);idle_play_rows.store(0);idle_test_limit.store(0);hold_idle_after_decode.store(false);held_idle_generation.store(0);
        require(opts.index_seconds>=0&&opts.index_seconds<=600,"NAV_INVALID_DURATION");
        require(!full_clip||(opts.progressive&&paths.size()==1),"FULL_CLIP_SINGLE_PROGRESSIVE_ONLY");
        const bool aligned=!opts.frame_offsets.empty();
        if(aligned){
            require(opts.progressive&&!full_clip&&opts.frame_offsets.size()==paths.size(),"ALIGNMENT_OPEN_CONTRACT");
            probe::alignment_starts(opts.frame_offsets);
        }
        require(opts.cache_mib<=128,"NAV_CACHE_BUDGET");
        require(!r.interactive||render,"NAV_INTERACTIVE_REQUIRES_RENDER");
        pending=false;clock_started=false;generation=0;desired=range_end=play_start=0;
        hold_after_decode.store(false);held_generation.store(0);worker_failed.store(false);
        r.inputs.resize(paths.size());
        input_paths=paths;navigation_locks.resize(paths.size());index_locks.resize(paths.size());navigation_dec.resize(paths.size());
        navigation_position.resize(paths.size());navigation_origin.assign(paths.size(),0);
        navigation_disabled.assign(paths.size(),0);
        navigation_codec_opens.store(0);navigation_fallbacks.store(0);navigation_reads.store(0);origin_reopens.store(0);origin_seals.store(0);indexed_gap_reads.store(0);
#ifdef PIXELSCOPE_RECOVERY_TEST_HOOKS
        force_origin_reopen.store(false);deny_navigation_for_test.store(false);skip_indexed_for_test.store(false);skip_append_for_test.store(false);append_eof_for_test.store(0);append_fault_idle_only.store(false);
#endif
        append_pts_fault.store(false);append_fault_reason.clear();
        std::vector<double> rates;
        r.stage="open";
        for(size_t i=0;i<paths.size();++i){
            open_checkpoint(opts.open_cancel);
            r.active_input=static_cast<int>(i);
            auto attr=GetFileAttributesW(paths[i].c_str());require(attr!=INVALID_FILE_ATTRIBUTES&&!(attr&FILE_ATTRIBUTE_DIRECTORY),"NAV_INPUT_NOT_FILE");
            if(opts.progressive&&(full_clip||phone_compare)){
                auto lock=std::make_unique<FileGuard>();
                // Acquire before initial decoder open, not after the source has
                // potentially been replaced. An unavailable lock retains the
                // original single-cursor behavior.
                if(lock->open(paths[i]))navigation_locks[i]=std::move(lock);
                auto index_lock=std::make_unique<FileGuard>();
                index_lock->open(paths[i],false);index_locks[i]=std::move(index_lock);
            }
            r.inputs[i].diag.allow_vfr=full_clip||phone_compare;
            dec.push_back(std::make_unique<Decoder>(utf8(paths[i].c_str()),hw,render,aligned||phone_compare?0:r.requested_seconds,r.inputs[i].diag,
                hw&&i?dec.front()->device_ref():nullptr,hw?static_cast<int>(r.queue_depth+2+(r.cache_mib?2:0)):0,
                opts.progressive&&(paths.size()==1||phone_compare)));
            rates.push_back(r.inputs[i].diag.fps);
        }
        r.active_input=-1;r.stage="index";
        const auto& first=r.inputs.front().diag;
        if(first.hdr_preview&&!phone_compare)hdr_color=probe::hdr::stream_color(*dec.front()->stream()->codecpar);
        if(!phone_compare)for(auto& in:r.inputs)require(in.diag.width==first.width&&in.diag.height==first.height,"NAV_DIMENSIONS_MISMATCH");
        probe::NStreamTimeline timeline(rates,full_clip||phone_compare,phone_compare);
        size_t expected=0;
        std::vector<size_t> counts;
        if(phone_compare){
            for(size_t i=0;i<dec.size();++i){
                r.active_input=static_cast<int>(i);
                const auto& d=r.inputs[i].diag;
                require(std::isfinite(d.duration_s)&&d.duration_s>0&&d.duration_s<=600,"PHONE_COMPARISON_DURATION_LIMIT_OR_UNKNOWN");
                auto count=dec[i]->predicted_playable_count();
                if(!count){
                    size_t decoded=0;
                    probe::Timeline timing(d.fps,true);
                    const std::function<void()> checkpoint=[&]{open_checkpoint(opts.open_cancel);};
                    while(auto* frame=dec[i]->next(&checkpoint)){
                        const auto pts=checked_pts(frame,d);
                        require(++decoded<=18000&&timing.accept(pts*av_q2d(dec[i]->stream()->time_base))<=600,
                            "PHONE_COMPARISON_DECODE_LIMIT");
                    }
                    require(decoded>0,"PHONE_COMPARISON_EMPTY");
                    count=decoded;
                    // Preserve the common device; reopen rather than treating a seek
                    // after EOF as proof of the decoder's first presented frame.
                    require(!hw||navigation_gpu_budget(i,true),"NAV_ORIGIN_REOPEN_GPU_BUDGET");
                    Diagnostics fresh;fresh.allow_vfr=true;
                    auto replacement=std::make_unique<Decoder>(utf8(paths[i].c_str()),hw,render,0,fresh,
                        hw?dec[i]->device_ref():nullptr,hw?static_cast<int>(r.queue_depth+2+(r.cache_mib?2:0)):0,true);
                    dec[i]=std::move(replacement);
                    r.inputs[i].diag=std::move(fresh);
                }
                counts.push_back(*count);
            }
            const auto plan=probe::phone_comparison_plan(counts,first.fps,opts.index_seconds);
            expected=plan.sets;phone_eof=plan.eof_at_end;r.active_input=-1;
        }else if(full_clip){
            // MP4 sample-table count is only the bounded upper limit. Full clip
            // predicts using an edit-aware index only when complete; EOF verifies it.
            const auto count=dec.front()->stream()->nb_frames;
            require(std::isfinite(first.duration_s)&&first.duration_s>0&&first.duration_s<=600,"FULL_CLIP_DURATION_LIMIT_OR_UNKNOWN");
            require(count>0&&count<=18000,"FULL_CLIP_FRAME_COUNT_LIMIT_OR_UNKNOWN");
            expected=static_cast<size_t>(count);r.container_sets=expected;
        }else if(aligned){
            std::vector<double> durations;
            for(const auto& decoder:dec){
                const auto* stream=decoder->stream();
                require(stream->duration!=AV_NOPTS_VALUE&&stream->duration>0,"ALIGNMENT_DURATION_UNKNOWN");
                durations.push_back(stream->duration*av_q2d(stream->time_base));
                const auto* par=stream->codecpar;
                require(par->color_trc!=AVCOL_TRC_SMPTE2084&&par->color_trc!=AVCOL_TRC_ARIB_STD_B67,
                        "ALIGNMENT_SDR_ONLY");
            }
            const auto plan=probe::alignment_plan(opts.frame_offsets,durations,first.fps,r.requested_seconds);
            expected=plan.expected;
            aligned_count=static_cast<unsigned>(plan.starts.size());
            for(size_t i=0;i<plan.starts.size();++i)aligned_start[i]=plan.starts[i];
        }else expected=static_cast<size_t>(std::ceil(r.requested_seconds*first.fps-.01));
        require(expected>0&&expected<=18000,"NAV_INDEX_LIMIT");
        const auto prediction=full_clip&&dec.front()->stream()->duration>0
            ?dec.front()->predicted_playable_count():std::nullopt;
        fast_full_clip=prediction.has_value();
        total_sets=prediction.value_or(expected);
        // The append oracle is independent of the Fast Seek setting. Use
        // metadata presentation order when qualified. Unsupported map layouts
        // use an independent cold software decode, never a seek-derived cursor.
        if(opts.progressive&&(full_clip||phone_compare)){
            append_pts.resize(paths.size());
            for(size_t i=0;i<paths.size();++i){
                open_checkpoint(opts.open_cancel);
                if(!index_locks[i]->same(paths[i],false))throw std::runtime_error(index_locks[i]->diagnostic(i,"before"));
                const auto* stream=dec[i]->stream();
                auto& pts=append_pts[i];
                std::optional<probe::mp4::Map> map;
                try{map=probe::mp4::read_map(std::filesystem::path(paths[i]));}
                catch(const std::exception&){map.reset();}
                if(map&&stream->nb_frames>0&&map->samples.size()==static_cast<size_t>(stream->nb_frames)&&
                   stream->time_base.num==1&&stream->time_base.den>0&&uint32_t(stream->time_base.den)==map->timescale&&
                   stream->start_time==0&&stream->duration>0&&uint64_t(stream->duration)==map->duration&&
                   map->codec==r.inputs[i].diag.codec){
                    for(const auto& row:map->presentation)pts.push_back(map->samples[row.sample].pts);
                }else{
                    Diagnostics reference;reference.allow_vfr=true;
                    Decoder oracle(utf8(paths[i].c_str()),false,false,0,reference,nullptr,0,true);
                    require(av_cmp_q(oracle.stream()->time_base,stream->time_base)==0,"NAV_INDEX_ORACLE_TIMEBASE");
                    const std::function<void()> checkpoint=[&]{open_checkpoint(opts.open_cancel);};
                    while(auto* frame=oracle.next(&checkpoint)){
                        const auto value=checked_pts(frame,r.inputs[i].diag);
                        require(pts.size()<18000&&(pts.empty()||value>pts.back()),"NAV_INDEX_ORACLE_ORDER");
                        pts.push_back(value);
                    }
                }
                if(!index_locks[i]->same(paths[i],false))throw std::runtime_error(index_locks[i]->diagnostic(i,"after"));
                require(!pts.empty()&&
                    (phone_compare?pts.size()==counts[i]:fast_full_clip?pts.size()==total_sets:
                        pts.size()<=expected&&expected-pts.size()<=2),
                    full_clip?"FULL_CLIP_FRAME_COUNT_MISMATCH":"NAV_INDEX_ORACLE_COUNT");
            }
        }
        if(opts.local_proof_playback){
            local_proof=std::make_unique<probe::LocalProofIndex>(total_sets,paths.size());
            local_lanes.resize(paths.size());local_eligible=true;local_ineligible_reason.clear();
            require(opts.cold_seek_packet_cap>0&&opts.cold_seek_packet_cap<=256,"LOCAL_PACKET_BUDGET");
            if(!phone_compare)counts={total_sets};
            for(size_t i=0;i<paths.size();++i){
                open_checkpoint(opts.open_cancel);
                try{
                    require(navigation_locks[i]&&navigation_locks[i]->same(paths[i]),"LOCAL_SOURCE_LOCK");
                    auto map=probe::mp4::read_map(std::filesystem::path(paths[i]));
                    const auto* stream=dec[i]->stream();
                    require(navigation_locks[i]->same(paths[i])&&(phone_compare||fast_full_clip)&&stream->nb_frames>0&&map.samples.size()==static_cast<size_t>(stream->nb_frames)&&
                        map.presentation.size()==counts[i]&&total_sets<=map.presentation.size()&&
                        stream->time_base.num==1&&stream->time_base.den>0&&uint32_t(stream->time_base.den)==map.timescale&&
                        stream->start_time==0&&stream->duration>0&&uint64_t(stream->duration)==map.duration&&
                        map.codec==r.inputs[i].diag.codec,"LOCAL_METADATA_MISMATCH");
                    local_lanes[i].map=std::move(map);
                }catch(const std::exception&){
                    local_eligible=false;local_ineligible_reason="LOCAL_METADATA_INELIGIBLE";break;
                }
            }
        }
        shadow_enabled=opts.cold_seek_shadow;
        shadow_cap=opts.cold_seek_packet_cap;
        if(shadow_enabled||(fast_preview&&!local_proof)){
            require(full_clip&&opts.progressive&&paths.size()==1&&shadow_cap>0&&shadow_cap<=256,"COLD_SHADOW_SCOPE");
            // Candidate parser failures are diagnostic fallback, not open failures.
            try{
                shadow_path=paths[0];
                require(!fast_preview||source_lock.same(shadow_path),"COLD_SOURCE_LOCK_UNAVAILABLE");
                shadow_size=std::filesystem::file_size(shadow_path);
                shadow_stamp=std::filesystem::last_write_time(shadow_path);
                auto map=probe::mp4::read_map(shadow_path);
                const auto* stream=dec[0]->stream();
                require(fast_full_clip&&map.samples.size()==expected&&map.presentation.size()==total_sets&&
                    stream->time_base.num==1&&stream->time_base.den>0&&uint32_t(stream->time_base.den)==map.timescale&&
                    stream->start_time==0&&stream->duration>0&&uint64_t(stream->duration)==map.duration&&
                    map.codec==r.inputs[0].diag.codec,"COLD_METADATA_MISMATCH");
                shadow_map=std::move(map);
            }catch(const std::exception&){
                shadow_map.reset();auto& reason=fast_preview?r.cold_preview_reason:r.shadow_reason;
                if(reason.empty())reason="COLD_METADATA_INELIGIBLE";
                source_lock.reset();
            }
        }
        if(opts.progressive)progressive=std::make_unique<probe::ProgressiveIndex>(rates,expected,
            full_clip?first.duration_s:aligned?static_cast<double>(expected)/first.fps:opts.index_seconds,
            full_clip,prediction.value_or(0),aligned,phone_compare);
        const auto begin=Clock::now();
        std::vector<double> normalized(paths.size());
        const auto initial=progressive?size_t{1}:expected;
        while((full_clip&&!fast_full_clip)||r.indexed<initial){
            probe::IndexedRow row{};
            for(size_t i=0;i<paths.size();++i){
                open_checkpoint(opts.open_cancel);
                r.active_input=static_cast<int>(i);
                auto& in=r.inputs[i];
                std::optional<probe::Timeline> skipped;
                if(aligned&&r.indexed==0){
                    skipped.emplace(in.diag.fps);
                    for(size_t k=0;k<aligned_start[i];++k){
                        open_checkpoint(opts.open_cancel);
                        auto* before=dec[i]->next();
                        const auto pts=checked_pts(before,in.diag);
                        validate_progressive_frame(before,i);
                        skipped->accept(pts*av_q2d(dec[i]->stream()->time_base));
                    }
                }
                auto* frame=dec[i]->next();
                if(full_clip&&!fast_full_clip){
                    if(!frame){
                        if(r.indexed!=expected)require(dec[i]->stream()->duration>0,"FULL_CLIP_EDIT_DURATION_MISMATCH");
                        require(append_pts.empty()||r.indexed==append_pts[0].size(),"NAV_INDEX_ORACLE_EOF");
                        total_sets=progressive->seal_full_clip();
                        r.playable_sets=total_sets;
                        break;
                    }
                    require(r.indexed<expected,"FULL_CLIP_FRAME_COUNT_MISMATCH");
                }
                if(origin_required())require(frame,"FULL_CLIP_FRAME_COUNT_MISMATCH");
                const auto pts=checked_pts(frame,in.diag);
                check_append_pts(i,r.indexed,pts);
                if(fast_preview&&render&&r.indexed==0&&i==0){
                    auto* tex=reinterpret_cast<ID3D11Texture2D*>(frame->data[0]);
                    if(tex){D3D11_TEXTURE2D_DESC desc{};tex->GetDesc(&desc);preview_seed_texture=desc;}
                }
                if(local_proof&&r.indexed==0&&local_eligible){
                    auto& lane=local_lanes[i];
                    if(!lane.map||pts!=lane.map->samples[lane.map->presentation[0].sample].pts){
                        local_eligible=false;local_ineligible_reason="LOCAL_SEED_MISMATCH";
                    }
                    if(hw){
                        auto* tex=reinterpret_cast<ID3D11Texture2D*>(frame->data[0]);
                        if(tex){D3D11_TEXTURE2D_DESC desc{};tex->GetDesc(&desc);lane.seed_texture=desc;}
                        else {local_eligible=false;local_ineligible_reason="LOCAL_SEED_TEXTURE";}
                    }
                }
                normalized[i]=static_cast<double>(pts)*av_q2d(dec[i]->stream()->time_base);
                if(aligned&&r.indexed==0){
                    skipped->accept(normalized[i]);
                    aligned_seed_seconds[i]=normalized[i];
                }
                in.diag.observe(normalized[i]);in.index.append(pts);
                if(!hw)in.luma.push_back(luma_hash(frame));
                if(progressive){
                    if(r.indexed==0&&in.diag.phone_preview){
                        const auto* side=av_frame_get_side_data(frame,AV_FRAME_DATA_DISPLAYMATRIX);
                        if(side){
                            const auto q=display_quarter_bytes(side->data,side->size);
                            require(q&&(!in.diag.rotation_known||in.diag.rotation_quarters==*q),"NAV_DISPLAY_MATRIX_CONFLICT");
                            in.diag.rotation_quarters=*q;in.diag.rotation_known=true;
                            in.diag.rotation=*q==3?-90.0:90.0*(*q);
                        }
                    }
                    if(r.indexed==0&&phone_compare&&render){
                        auto color=probe::hdr::stream_color(*dec[i]->stream()->codecpar,!in.diag.hdr_preview);
                        color.rotation=in.diag.rotation_quarters;
                        if(color.range==AVCOL_RANGE_UNSPECIFIED)
                            color.range=frame->color_range==AVCOL_RANGE_UNSPECIFIED?AVCOL_RANGE_MPEG:frame->color_range;
                        if(color.chroma==AVCHROMA_LOC_UNSPECIFIED)
                            color.chroma=frame->chroma_location==AVCHROMA_LOC_UNSPECIFIED?AVCHROMA_LOC_LEFT:frame->chroma_location;
                        auto info=probe::hdr::inspect_frame(*frame,color,dec.front()->gpu()->device);
                        phone_sources.push_back({static_cast<UINT>(frame->width),static_cast<UINT>(frame->height),color,info});
                    }else if(r.indexed==0&&hdr_color){
                        hdr_color->rotation=in.diag.rotation_quarters;
                        // Resolve absent stream metadata once from the first frame;
                        // reject later explicit conflicts instead of changing preview.
                        if(hdr_color->range==AVCOL_RANGE_UNSPECIFIED)
                            hdr_color->range=frame->color_range==AVCOL_RANGE_UNSPECIFIED?AVCOL_RANGE_MPEG:frame->color_range;
                        if(hdr_color->chroma==AVCHROMA_LOC_UNSPECIFIED)
                            hdr_color->chroma=frame->chroma_location==AVCHROMA_LOC_UNSPECIFIED?AVCHROMA_LOC_LEFT:frame->chroma_location;
                        first_hdr=probe::hdr::inspect_frame(*frame,*hdr_color,dec.front()->gpu()->device);
                    }else validate_progressive_frame(frame,i);
                    row[i]={pts,normalized[i],hw?0:in.luma.back(),frame_duration(frame,i)};
                }
            }
            if(full_clip&&r.playable_sets)break;
            timeline.accept(normalized);
            const bool final=origin_required()&&total_sets==1;
            if(final)for(size_t i=0;i<dec.size();++i)if(verify_end(0,i)){
                open_checkpoint(opts.open_cancel);
                require(!dec[i]->next(),"FULL_CLIP_FRAME_COUNT_MISMATCH");
                open_checkpoint(opts.open_cancel);
            }
            if(progressive)progressive->append(r.indexed,row,final);
            if(shadow_map&&r.indexed==0&&row[0].pts!=shadow_map->samples[shadow_map->presentation[0].sample].pts){
                shadow_map.reset();(fast_preview?r.cold_preview_reason:r.shadow_reason)="COLD_SEED_MISMATCH";
            }
            ++r.indexed;
        }
        open_checkpoint(opts.open_cancel);
        if(!progressive)require(timeline.covered(r.requested_seconds),"NAV_INDEX_INCOMPLETE");
        if(hw)drain_gpu(dec.front()->gpu());
        open_checkpoint(opts.open_cancel);
        r.index_ms=seconds(begin)*1000;r.active_input=-1;
        if(hw){
            for(auto& d:dec)require(d->gpu()==dec.front()->gpu(),"NAV_DEVICE_MISMATCH");
            ComPtr<ID3D11Multithread> mt;
            hr(dec.front()->gpu()->device_context->QueryInterface(IID_PPV_ARGS(&mt)),"NAV multithread");
            mt->SetMultithreadProtected(TRUE);require(mt->GetMultithreadProtected()!=FALSE,"NAV_MULTITHREAD_PROTECTION");
        }

        first_time_base=av_q2d(dec.front()->stream()->time_base);
        period=1.0/r.inputs.front().diag.fps;
        mailbox=std::make_unique<probe::SessionQueue<NavResult>>(r.queue_depth);
        cache=std::make_unique<probe::FrameCache<FrameSet>>(2,uint64_t(r.cache_mib)*1024*1024);
        position.resize(paths.size());from_origin.resize(paths.size(),false);
        if(progressive&&(!origin_required()||total_sets>1)&&(!full_clip||fast_full_clip)){
            for(size_t i=0;i<paths.size();++i){position[i]=0;from_origin[i]=true;}
        }
        worker_progress.store(0);observed_worker_progress=0;
        worker=std::thread([this]{try{worker_loop();}catch(...){worker_failed.store(true);}});
        state.opened();r.stage="ready";
    }
    void check_append_pts(size_t i,size_t ordinal,int64_t pts){
        if(append_pts.empty())return;
        const auto& expected=append_pts.at(i);
        if(ordinal>=expected.size()||pts!=expected[ordinal]){
            const auto reason="NAV_INDEX_SAMPLE_PTS_MISMATCH src="+std::to_string(i+1)+
                " target="+std::to_string(ordinal)+" expected_pts="+
                (ordinal<expected.size()?std::to_string(expected[ordinal]):"none")+
                " actual_pts="+std::to_string(pts);
            remember_append_fault(reason);
            throw std::runtime_error(reason);
        }
    }
    double frame_duration(const AVFrame* frame,size_t stream)const{
        const double duration=frame->duration*av_q2d(dec[stream]->stream()->time_base);
        return std::isfinite(duration)&&duration>0?duration:0;
    }
    void validate_progressive_frame(AVFrame* f,size_t i)const{
        if(!render)return;
        if(phone_compare){
            const auto& source=phone_sources.at(i);
            const auto info=probe::hdr::inspect_frame(*f,source.input,dec.front()->gpu()->device);
            require(info.format==source.first.format&&info.texture_width==source.first.texture_width&&
                info.texture_height==source.first.texture_height&&f->width==static_cast<int>(source.width)&&
                f->height==static_cast<int>(source.height),"PHONE_TEXTURE_CHANGED");
            return;
        }
        if(hdr_color){probe::hdr::inspect_frame(*f,*hdr_color,dec.front()->gpu()->device);return;}
        require(f->color_trc!=AVCOL_TRC_SMPTE2084&&f->color_trc!=AVCOL_TRC_ARIB_STD_B67,"NAV_UNSUPPORTED_HDR");
        require(f->colorspace==AVCOL_SPC_BT709||f->colorspace==AVCOL_SPC_UNSPECIFIED,"NAV_UNSUPPORTED_MATRIX");
        require(f->color_primaries==AVCOL_PRI_BT709||f->color_primaries==AVCOL_PRI_UNSPECIFIED,"NAV_UNSUPPORTED_PRIMARIES");
        const auto& d=r.inputs[i].diag;
        require(frame_rotation_matches(*f,d.rotation_quarters,d.phone_preview),"NAV_UNSUPPORTED_DISPLAY_MATRIX");
    }
    // Exact target resolution shared by progressive and pre-indexed paths.
    // A successful keyframe seek is not proof of an exact output ordinal:
    // B-frame reorder/edit-list preroll can skip or return unindexed PTS.
    AVFrame* resolve_existing_on(size_t i,size_t target,const probe::NavRequest& request,NavResult& result,
                              Decoder& decoder,std::optional<size_t>& cursor,uint8_t& origin_cursor,
                              bool require_origin){
        const auto& in=r.inputs[i];
        const auto pts_at=[&](size_t n){return progressive?progressive->at(n,i).pts:in.index.at(n);};
        const auto find=[&](int64_t pts){return progressive?progressive->find(i,pts):in.index.find(pts);};
        const auto wanted=pts_at(target),first=pts_at(0);
        const auto wanted_luma=hw?0:progressive?progressive->at(target,i).luma:in.luma.at(target);
        const size_t limit=total_sets+18000;
        const bool forward=cursor&&*cursor<target&&target-*cursor<=30
            &&(!require_origin||origin_cursor);
        const int begin=(require_origin&&!forward)||(origin_required()&&target==0)?2:forward?0:1;
        std::string reason="NAV_SEEK_WORK_LIMIT";
        std::optional<int64_t> observed;
        std::optional<size_t> failed_previous;int failed_attempt=begin;
        // 0: trusted short forward continuation. 1: ordinary keyframe seek.
        // 2: earliest seekable DTS. 3: actual cold OPEN, not another seek.
        // Only reopen a source whose original file identity is still locked.
        // Cold origin recovery is not the optional fast-navigation lane.
        // A share-backed source with a verified index identity may reopen.
        const bool can_reopen=(full_clip||phone_compare)&&index_locks[i];
        const bool allow_indexed_gap=progressive&&origin_required()&&!require_origin;
        const int last=can_reopen?3:2;
        for(int attempt=begin;attempt<=last;++attempt){
            if(require_origin&&attempt==1)continue;
            failed_attempt=attempt;failed_previous.reset();observed.reset();
            if(!mailbox->current(request.generation))return nullptr;
            std::optional<size_t> previous=attempt==0?cursor:std::nullopt;
            bool origin=attempt==0&&origin_cursor;
            bool gap_read=false;
            cursor.reset();origin_cursor=false;
            if(attempt==3){
                try{
                    require(index_locks[i]->same(input_paths[i],false),"NAV_ORIGIN_REOPEN_SOURCE_MISMATCH");
                    if(hw&&!navigation_gpu_budget(i,true)){reason="NAV_ORIGIN_REOPEN_GPU_BUDGET";break;}
                    Diagnostics fresh;fresh.allow_vfr=true;
                    decoder.reopen_origin(utf8(input_paths[i].c_str()),render,fresh,
                        hw?static_cast<int>(r.queue_depth+2+(r.cache_mib?2:0)):0);
                    require(index_locks[i]->same(input_paths[i],false),"NAV_ORIGIN_REOPEN_SOURCE_MISMATCH");
                    ++origin_reopens;
                }catch(const std::exception& e){
                    reason=std::string("NAV_ORIGIN_REOPEN_FAILED:")+e.what();break;
                }
            }else if(attempt!=0&&!decoder.seek_to_pts(attempt==1?wanted:decoder.earliest_seek_pts(first))){
                reason="NAV_SEEK_KEYFRAME_FAILED";continue;
            }
            reason="NAV_SEEK_WORK_LIMIT";observed.reset();
            for(size_t work=0;work<limit;++work){
                if(!mailbox->current(request.generation))return nullptr;
                AVFrame* frame=nullptr;
                try{frame=decoder.next();}
                catch(const std::runtime_error& e){
                    if(!can_reopen)throw;
                    if(!mailbox->current(request.generation))return nullptr;
                    // A damaged seek/flush decoder may throw before yielding
                    // a usable PTS. Retry only inside the bounded strategy
                    // ladder. Actual format/color validation below stays fatal.
                    reason=std::string("NAV_SEEK_DECODE_FAILED:")+e.what();break;
                }
                if(!frame){reason="NAV_EARLY_EOF";break;}
                const auto pts=checked_pts(frame,in.diag);observed=pts;failed_previous=previous;++result.decoded;++worker_progress;
                if(attempt>=2&&origin_required()&&(&decoder==dec[i].get()))++result.origin_replayed;
                if(progressive)validate_progressive_frame(frame,i);
                if(hold_after_decode.load()){
                    held_generation.store(request.generation);
                    while(hold_after_decode.load()&&mailbox->current(request.generation))Sleep(1);
                }
                if(!mailbox->current(request.generation))return nullptr;
                if(pts<first){if(previous||attempt==3){reason="NAV_SEEK_REWIND";break;}continue;}
                const auto ordinal=find(pts);
                if(!ordinal||*ordinal>target||(attempt<3&&force_reopen())){
                    reason="NAV_SEEK_OVERSHOT_OR_UNINDEXED";break;
                }
                // Test hook simulates a missing known output immediately
                // before an otherwise exact target. It does not change PTS.
                if(skip_indexed()&&target>1&&*ordinal==target-1)continue;
                const auto step=probe::indexed_cursor_step(previous,*ordinal,attempt>=2,allow_indexed_gap&&attempt==3&&!gap_read);
                if(step==probe::CursorStep::invalid){
                    reason=require_origin?"NAV_INDEX_ORIGIN_DISCONTINUITY":"NAV_SEEK_DISCONTINUITY";break;
                }
                if(step==probe::CursorStep::indexed_gap){origin=false;gap_read=true;}
                if(!hw&&(attempt==3||*ordinal==target||(attempt>=2&&!previous))){
                    const auto hash=*ordinal==target?wanted_luma:
                        progressive?progressive->at(*ordinal,i).luma:in.luma.at(*ordinal);
                    if(luma_hash(frame)!=hash){reason="NAV_SW_LUMA_MISMATCH";break;}
                }
                if(attempt>=2&&!previous&&*ordinal==0)origin=true;
                previous=ordinal;
                if(*ordinal!=target)continue;
                cursor=target;origin_cursor=origin;if(gap_read)++indexed_gap_reads;return frame;
            }
        }
        if(!mailbox->current(request.generation))return nullptr;
        throw std::runtime_error(reason+" src="+std::to_string(i+1)+" target="+std::to_string(target)+
            " prev="+(failed_previous?std::to_string(*failed_previous):"none")+" attempt="+std::to_string(failed_attempt)+
            " expected_pts="+std::to_string(wanted)+" actual_pts="+(observed?std::to_string(*observed):"none"));
    }
    AVFrame* resolve_existing(size_t i,size_t target,const probe::NavRequest& request,NavResult& result,
                              bool require_origin=false){
        return resolve_existing_on(i,target,request,result,*dec[i],position[i],from_origin[i],require_origin);
    }
    bool primary_at_frontier(size_t i,size_t frontier)const{
        return frontier&&position[i]==std::optional<size_t>{frontier-1}&&from_origin[i];
    }
    bool navigation_gpu_budget(size_t i,bool strict=false)const{
        if(!hw)return true;
        // DXGI budget is process-specific and dynamic. Estimate a conservative
        // full P010 decoder pool plus headroom before allocating an extra
        // codec; do not infer a successful allocation from nominal VRAM.
        ComPtr<IDXGIDevice> device;
        ComPtr<IDXGIAdapter> adapter;
        ComPtr<IDXGIAdapter3> budget_adapter;
        DXGI_QUERY_VIDEO_MEMORY_INFO info{};
        if(FAILED(dec.front()->gpu()->device->QueryInterface(IID_PPV_ARGS(&device)))||
           FAILED(device->GetAdapter(&adapter))||FAILED(adapter.As(&budget_adapter))||
           FAILED(budget_adapter->QueryVideoMemoryInfo(0,DXGI_MEMORY_SEGMENT_GROUP_LOCAL,&info)))
            return !strict&&dec.size()==1;
        const auto& d=r.inputs[i].diag;
        uint64_t estimate=uint64_t(d.width)*d.height*3*32+128ull*1024*1024;
        if(i<local_lanes.size()&&local_lanes[i].seed_texture){
            const auto& seed=*local_lanes[i].seed_texture;
            const auto pixels=uint64_t(seed.Width)*seed.Height;
            if(seed.Format==DXGI_FORMAT_NV12||seed.Format==DXGI_FORMAT_P010)
                estimate=(seed.Format==DXGI_FORMAT_NV12?((pixels*3+1)/2):pixels*3)*
                    (uint64_t(seed.ArraySize)+2)+128ull*1024*1024;
        }
        return info.Budget>info.CurrentUsage&&info.Budget-info.CurrentUsage>=estimate;
    }
    Decoder& navigation_decoder(size_t i){
        require(!navigation_disabled[i]&&navigation_locks[i],"NAV_CURSOR_SOURCE_UNAVAILABLE");
        require(!deny_navigation(),"NAV_CURSOR_GPU_BUDGET");
        if(!navigation_dec[i]){
            // The lock protects the originally opened file. Check the path
            // identity around secondary open (including reparse-point races);
            // an existing demuxer's file handle is stable, so no per-frame
            // file reopen on the playback hot path.
            require(navigation_locks[i]->same(input_paths[i]),"NAV_CURSOR_SOURCE_UNAVAILABLE");
            require(navigation_gpu_budget(i),"NAV_CURSOR_GPU_BUDGET");
            Diagnostics diag;diag.allow_vfr=true;
            auto next=std::make_unique<Decoder>(utf8(input_paths[i].c_str()),hw,render,0,diag,
                hw?dec.front()->device_ref():nullptr,hw?static_cast<int>(r.queue_depth+2+(r.cache_mib?2:0)):0,true);
            require(navigation_locks[i]->same(input_paths[i])&&
                diag.width==r.inputs[i].diag.width&&diag.height==r.inputs[i].diag.height&&
                av_cmp_q(next->stream()->time_base,dec[i]->stream()->time_base)==0,
                "NAV_CURSOR_SOURCE_MISMATCH");
            navigation_dec[i]=std::move(next);++navigation_codec_opens;
        }
        return *navigation_dec[i];
    }
    void reset_navigation(size_t i,bool disable=false){
        if(i==0)candidate_guard.reset();
        if(i<local_lanes.size())local_lanes[i].guard.reset();
        navigation_position[i].reset();navigation_origin[i]=0;navigation_dec[i].reset();
        if(disable)navigation_disabled[i]=1;
    }
    AVFrame* resolve_verified(size_t i,size_t target,size_t frontier,const probe::NavRequest& request,NavResult& result,
                              bool protect_frontier){
        const bool preserve=origin_required()&&frontier<total_sets&&primary_at_frontier(i,frontier);
        if(preserve&&target+1==frontier&&!hold_after_decode.load()){
            if(!mailbox->current(request.generation))return nullptr;
            auto* frame=dec[i]->current_frame();
            require(checked_pts(frame,r.inputs[i].diag)==progressive->at(target,i).pts,"NAV_FRONTIER_IDENTITY");
            validate_progressive_frame(frame,i);
            if(!hw)require(luma_hash(frame)==progressive->at(target,i).luma,"NAV_SW_LUMA_MISMATCH");
            return frame;
        }
        if(preserve&&!navigation_disabled[i]&&navigation_locks[i]){
            try{
                if(i==0)candidate_guard.reset();
                if(i<local_lanes.size())local_lanes[i].guard.reset();
                auto& decoder=navigation_decoder(i);
                auto* frame=resolve_existing_on(i,target,request,result,decoder,navigation_position[i],navigation_origin[i],false);
                if(frame)++navigation_reads;
                return frame;
            }catch(const std::exception&){
                reset_navigation(i,true);++navigation_fallbacks;
                if(!mailbox->current(request.generation))return nullptr;
                // Exact original path including origin-aware prefill. A second
                // NVDEC/D3D11VA context is optional on resource-limited devices.
            }
        }
        // Do not destroy an intact multi-source origin simply to read a
        // known row on resource-limited hardware. The caller releases any
        // partial result and seals the remaining prefix once, then retries.
        if(protect_frontier&&preserve)throw NeedOriginSeal{};
        // Indexed reads need exact identity, not a reconstructed prefix.
        // The strict origin contract is used only when appending new rows.
        return resolve_existing(i,target,request,result,false);
    }
    void retain(FrameSet& set,AVFrame* frame,bool& cacheable){
        FrameRef ref(av_frame_clone(frame));require(ref!=nullptr,"NAV_FRAME_REF_FAILED");
        const auto bytes=frame_bytes(frame,hw);
        if(!bytes)cacheable=false;else set.bytes+=bytes;
        set.frames.push_back(std::move(ref));
    }
    // Opt-in candidate lane uses an independent demuxer/codec on this worker.
    // Shadow hashes for comparison; preview returns a separate provisional
    // frame. Neither changes the authoritative decoder cursor/cache/index.
    std::optional<ShadowEvidence> cold_candidate(const probe::NavRequest& request,NavResult& result){
        result.shadow_attempted=true;
        const auto start=Clock::now();
        std::optional<ShadowEvidence> proof;
        std::unique_ptr<probe::mp4::CandidateGuard> transient_guard;
        probe::mp4::CandidateGuard* guard=nullptr;
        size_t packet_base=0;
        try{
            require(bool(shadow_map),"COLD_METADATA_INELIGIBLE");
            const bool continuation_candidate=fast_preview&&candidate_guard&&navigation_dec[0]&&candidate_guard->can_advance(request.ordinal);
            auto unchanged=[&]{
                return (!fast_preview||source_lock.same(shadow_path))&&shadow_size==std::filesystem::file_size(shadow_path)&&
                    shadow_stamp==std::filesystem::last_write_time(shadow_path);
            };
            require(continuation_candidate||unchanged(),"COLD_SOURCE_CHANGED");
            size_t checkpoints=0;
            const std::function<void()> checkpoint=[&]{
                require(mailbox->current(request.generation),"COLD_CANCELLED");
                require(seconds(start)<15.0&&++checkpoints<=500000,"COLD_WORK_LIMIT");
            };
            const std::function<void(const AVPacket&)> observe=[&](const AVPacket& p){
                guard->packet(p.pts,p.dts,p.pos,p.size,bool(p.flags&AV_PKT_FLAG_KEY),
                    bool(p.flags&AV_PKT_FLAG_DISCARD),bool(p.flags&AV_PKT_FLAG_CORRUPT));
            };
            checkpoint();
            Diagnostics diag;diag.allow_vfr=true;
            std::unique_ptr<Decoder> transient;
            Decoder* candidate=nullptr;
            if(fast_preview&&navigation_locks[0]){
                require(!navigation_disabled[0],"COLD_NAV_CURSOR_DISABLED");
                navigation_position[0].reset();navigation_origin[0]=0;
                candidate=&navigation_decoder(0);
                if(candidate_guard&&candidate_guard->can_advance(request.ordinal)){
                    guard=candidate_guard.get();packet_base=guard->packets();
                    guard->advance(request.ordinal,shadow_cap);result.candidate_continuation=true;
                }else{
                    candidate_guard=std::make_unique<probe::mp4::CandidateGuard>(*shadow_map,request.ordinal,shadow_cap);
                    guard=candidate_guard.get();
                }
            }else{
                transient=std::make_unique<Decoder>(utf8(shadow_path.c_str()),hw,render,0,diag,hw?dec[0]->device_ref():nullptr,0,true);
                candidate=transient.get();
                transient_guard=std::make_unique<probe::mp4::CandidateGuard>(*shadow_map,request.ordinal,shadow_cap);
                guard=transient_guard.get();
            }
            checkpoint();
            if(!result.candidate_continuation)require(candidate->seek_to_pts(guard->anchor_dts()),"COLD_KEY_SEEK_FAILED");
            while(auto* f=candidate->next(&checkpoint,&observe)){
                checkpoint();
                const auto pts=checked_pts(f,r.inputs[0].diag);
                validate_progressive_frame(f,0);
                require(f->decode_error_flags==0,"COLD_DECODE_ERROR");
                if(!guard->frame(pts))continue;
                std::optional<ShadowEvidence> evidence;
                std::shared_ptr<FrameSet> preview;
                if(fast_preview){
                    if(render){
                        auto* texture=reinterpret_cast<ID3D11Texture2D*>(f->data[0]);
                        require(texture&&preview_seed_texture,"COLD_PREVIEW_TEXTURE");
                        D3D11_TEXTURE2D_DESC desc{};texture->GetDesc(&desc);
                        const auto& seed=*preview_seed_texture;
                        ComPtr<ID3D11Device> device;texture->GetDevice(&device);
                        require(device.Get()==dec[0]->gpu()->device&&
                            reinterpret_cast<uintptr_t>(f->data[1])<desc.ArraySize&&
                            desc.Width==seed.Width&&desc.Height==seed.Height&&desc.Format==seed.Format&&
                            desc.MipLevels==seed.MipLevels&&desc.SampleDesc.Count==seed.SampleDesc.Count&&
                            desc.BindFlags==seed.BindFlags,"COLD_PREVIEW_TEXTURE_MISMATCH");
                    }
                    preview=std::make_shared<FrameSet>();
                    bool cacheable=false;
                    retain(*preview,f,cacheable);
                    preview->bytes=0; // never enters authoritative cache
                }else evidence=shadow_evidence(f,hw);
                if(hold_after_decode.load()){
                    held_generation.store(request.generation);
                    while(hold_after_decode.load()&&mailbox->current(request.generation))Sleep(1);
                }
                if(local_proof){
                    result.candidate_sample=probe::IndexedSample{pts,pts*av_q2d(dec[0]->stream()->time_base),
                        hw?0:luma_hash(f),frame_duration(f,0)};
                    if(request.ordinal+1==total_sets){
                        require(!candidate->next(&checkpoint,&observe),"COLD_LOCAL_EOF_MISMATCH");
                        result.candidate_sample->duration_seconds=progressive->local_final_tail(request.ordinal,*result.candidate_sample);
                    }
                }
                checkpoint();require(continuation_candidate||unchanged(),"COLD_SOURCE_CHANGED");
                if(fast_preview){result.set=std::move(preview);result.provisional=true;}
                else proof=std::move(evidence);
                break;
            }
            require(bool(proof)||result.provisional,"COLD_TARGET_NOT_DECODED");
        }catch(const std::exception& e){
            if(guard)result.shadow_packets=guard->packets()-packet_base;
            guard=nullptr;
            const std::string reason=e.what();
            const bool disable=reason=="NAV_CURSOR_GPU_BUDGET"||reason=="NAV_CURSOR_SOURCE_UNAVAILABLE"||
                reason=="NAV_CURSOR_SOURCE_MISMATCH"||reason=="COLD_NAV_CURSOR_DISABLED";
            if(fast_preview&&!navigation_dec.empty())reset_navigation(0,disable);
            proof.reset();result.set.reset();result.candidate_sample.reset();result.provisional=false;result.candidate_continuation=false;
            result.shadow_reason=reason.rfind("COLD_",0)==0?reason:
                reason.rfind("NAV_CURSOR_",0)==0?"COLD_"+reason:"COLD_NATIVE_FAILURE";
        }
        if(guard)result.shadow_packets=guard->packets()-packet_base;
        result.shadow_ms=seconds(start)*1000;
        return proof;
    }
    // Prove every member of a comparison set before publishing any of it.
    // Reuse the secondary cursor per source; no additional decoder ownership.
    bool local_candidate(const probe::NavRequest& request,NavResult& result){
        result.shadow_attempted=true;
        const auto start=Clock::now();
        if(!local_eligible){result.shadow_reason=local_ineligible_reason;return false;}
        auto set=std::make_shared<FrameSet>();
        probe::IndexedRow row{};
        bool continuations=true;
        size_t current=0;
        try{
            require(local_eligible,"LOCAL_METADATA_INELIGIBLE");
            size_t checkpoints=0;
            const std::function<void()> checkpoint=[&]{
                require(mailbox->current(request.generation),"LOCAL_CANCELLED");
                require(seconds(start)<15.0&&++checkpoints<=500000,"LOCAL_WORK_LIMIT");
            };
            for(size_t i=0;i<dec.size();++i){
                current=i;result.input=static_cast<int>(i);checkpoint();
                auto& lane=local_lanes[i];
                require(lane.map&&navigation_locks[i]&&!navigation_disabled[i],"LOCAL_SOURCE_UNAVAILABLE");
                auto& candidate=navigation_decoder(i);
                navigation_position[i].reset();navigation_origin[i]=0;
                const bool continuation=lane.guard&&lane.guard->can_advance(request.ordinal);
                size_t base=0;
                if(continuation){base=lane.guard->packets();lane.guard->advance(request.ordinal,shadow_cap);}
                else{
                    continuations=false;
                    lane.guard=std::make_unique<probe::mp4::CandidateGuard>(*lane.map,request.ordinal,shadow_cap);
                    require(candidate.seek_to_pts(lane.guard->anchor_dts()),"LOCAL_KEY_SEEK_FAILED");
                }
                auto& guard=*lane.guard;
                const std::function<void(const AVPacket&)> observe=[&](const AVPacket& p){
                    guard.packet(p.pts,p.dts,p.pos,p.size,bool(p.flags&AV_PKT_FLAG_KEY),
                        bool(p.flags&AV_PKT_FLAG_DISCARD),bool(p.flags&AV_PKT_FLAG_CORRUPT));
                };
                bool found=false;
                while(auto* f=candidate.next(&checkpoint,&observe)){
                    checkpoint();const auto pts=checked_pts(f,r.inputs[i].diag);
                    validate_progressive_frame(f,i);require(f->decode_error_flags==0,"LOCAL_DECODE_ERROR");
                    if(!guard.frame(pts))continue;
                    if(hw){
                        require(f->format==AV_PIX_FMT_D3D11&&lane.seed_texture,"LOCAL_TEXTURE");
                        auto* texture=reinterpret_cast<ID3D11Texture2D*>(f->data[0]);
                        require(texture,"LOCAL_TEXTURE");
                        D3D11_TEXTURE2D_DESC desc{};texture->GetDesc(&desc);
                        const auto& seed=*lane.seed_texture;
                        ComPtr<ID3D11Device> device;texture->GetDevice(&device);
                        require(device.Get()==dec.front()->gpu()->device&&
                            reinterpret_cast<uintptr_t>(f->data[1])<desc.ArraySize&&
                            desc.Width==seed.Width&&desc.Height==seed.Height&&desc.Format==seed.Format&&
                            desc.MipLevels==seed.MipLevels&&desc.SampleDesc.Count==seed.SampleDesc.Count&&
                            desc.BindFlags==seed.BindFlags,"LOCAL_TEXTURE_MISMATCH");
                    }
                    bool cacheable=false;retain(*set,f,cacheable);
                    row[i]={pts,pts*av_q2d(dec[i]->stream()->time_base),hw?0:luma_hash(f),frame_duration(f,i)};
                    if(verify_end(request.ordinal,i))
                        require(!candidate.next(&checkpoint,&observe),"LOCAL_EOF_MISMATCH");
                    if(full_clip&&request.ordinal+1==total_sets)
                        row[i].duration_seconds=progressive->local_final_tail(request.ordinal,row[i]);
                    found=true;break;
                }
                result.shadow_packets+=guard.packets()-base;
                require(found,"LOCAL_TARGET_NOT_DECODED");
            }
            if(hold_after_decode.load()){
                held_generation.store(request.generation);
                while(hold_after_decode.load()&&mailbox->current(request.generation))Sleep(1);
            }
            checkpoint();
        }catch(const std::exception& e){
            set.reset(); // release all retained GPU surfaces before destroying the codecs
            const std::string why=e.what();
            result.shadow_reason=!local_eligible?local_ineligible_reason:why;
            const bool resource=why=="NAV_CURSOR_GPU_BUDGET"||why=="NAV_CURSOR_SOURCE_UNAVAILABLE"||why=="NAV_CURSOR_SOURCE_MISMATCH";
            if(resource){local_eligible=false;local_ineligible_reason=why;}
            for(size_t i=0;i<local_lanes.size();++i)
                if(resource||local_lanes[i].guard||i==current)reset_navigation(i,resource&&i==current);
            result.shadow_ms=seconds(start)*1000;
            return false;
        }
        // Conflicting evidence is a fault, not an ordinary candidate rejection.
        local_proof->put_row(request.ordinal,row);
        set->bytes=0;result.set=std::move(set);result.locally_verified=true;
        result.candidate_continuation=continuations;result.shadow_ms=seconds(start)*1000;
        return true;
    }
    // Only the existing decode worker extends the index. An unverified jump
    // advances from the contiguous frontier, not from an estimated ordinal.
    // Cancellation may leave a valid complete row committed, but never a partial row.
    bool progressive_resolve(const probe::NavRequest& request,NavResult& result,bool index_only=false,bool seal_before_seek=false){
        const auto target=request.ordinal;
        std::optional<ShadowEvidence> shadow;
        const bool preview_eligible=fast_preview&&(!render||
            (verified_render_ready.load()&&!preview_render_disabled.load()));
        const auto initial_frontier=progressive->size();
        // Normal sequential play remains on the primary cursor. Only a
        // non-contiguous target uses sparse local proof; global reconciliation
        // remains independent and can retire that proof later.
        const bool local_request=local_proof&&(!render||(verified_render_ready.load()&&!preview_render_disabled.load()))&&target>initial_frontier;
        const bool preview_request=!local_proof&&!request.paced&&target>=initial_frontier;
        if(!index_only&&local_request){
            bool origin_intact=origin_required();
            for(size_t i=0;i<dec.size();++i)origin_intact=origin_intact&&primary_at_frontier(i,initial_frontier);
            if(origin_intact){
                if(local_candidate(request,result))return mailbox->current(request.generation);
                if(!mailbox->current(request.generation))return false;
            }else{
                // A cancelled/failed exact cursor repair must not be bypassed
                // by local proof. Restore the contiguous origin on this request.
                result.shadow_attempted=true;result.shadow_reason="LOCAL_ORIGIN_REPAIR";
            }
        }
        if(!index_only&&preview_request&&(shadow_enabled||preview_eligible)){
            shadow=cold_candidate(request,result);
            if(!mailbox->current(request.generation))return false;
            if(result.provisional)return true;
        }
        if(index_only)require(target==progressive->size()||
            (seal_before_seek&&target+1==total_sets),"IDLE_INDEX_FRONTIER");
        // Cached verified rows never move the origin. Keep it intact for
        // extension; resource-limited multi-source seeks may seal it first.
        const auto frontier=progressive->size();
        bool intact=origin_required()&&frontier<total_sets;
        for(size_t i=0;i<dec.size();++i)intact=intact&&primary_at_frontier(i,frontier);
        if(!index_only&&!hold_after_decode.load())result.set=cache->get(target);
        result.cache_hit=bool(result.set);
        if(result.cache_hit){
            if(!hw)for(size_t i=0;i<dec.size();++i)
                require(luma_hash(result.set->frames[i].get())==progressive->at(target,i).luma,"NAV_CACHE_LUMA_MISMATCH");
            return true;
        }
        auto set=index_only?std::shared_ptr<FrameSet>{}:std::make_shared<FrameSet>();bool cacheable=true;
        if(target<progressive->size()){
            try{
                for(size_t i=0;i<dec.size();++i){
                    result.input=static_cast<int>(i);
                    if(!mailbox->current(request.generation))return false;
                    auto* frame=resolve_verified(i,target,frontier,request,result,phone_compare&&intact);
                    if(!frame)return false;
                    retain(*set,frame,cacheable);
                }
            }catch(const NeedOriginSeal&){
                // No primary has moved: all lanes started at the frontier,
                // and only secondary reads / direct frontier refs preceded
                // the sentinel. Release optional codecs and partial refs.
                set.reset();
                for(size_t i=0;i<dec.size();++i){
                    require(primary_at_frontier(i,frontier),"NAV_SEAL_ORIGIN_LOST");
                    reset_navigation(i);
                }
                cache->clear();
                const probe::NavRequest seal{request.generation,total_sets-1,false};
                if(!progressive_resolve(seal,result,true,true)||!mailbox->current(request.generation))return false;
                require(progressive->size()==total_sets,"NAV_SEAL_INCOMPLETE");
                ++origin_seals;
                // Now every ordinal is verified and the actual limiting EOF
                // is confirmed. A primary seek cannot damage the index.
                return progressive_resolve(request,result);
            }
        }else{
            for(size_t n=progressive->size();n<=target;++n){
                require(n>0,"PROGRESSIVE_SEED_MISSING");
                probe::IndexedRow row{};
                // A spare multi-source row must be atomic even if a new
                // generation arrives between sources. Before first decode
                // it is cancellable; afterwards finish the bounded row and
                // (if limiting tail) actual EOF without publication.
                bool all_at_frontier=origin_required();
                for(size_t i=0;i<dec.size();++i)all_at_frontier=all_at_frontier&&primary_at_frontier(i,n);
                const bool complete_row=origin_required()&&(
                    (index_only&&(seal_before_seek||local_proof||n+1<total_sets))||(local_proof&&all_at_frontier));
                for(size_t i=0;i<dec.size();++i){
                    result.input=static_cast<int>(i);
                    if(!mailbox->current(request.generation)&&!(complete_row&&i>0)){
                        return false;
                    }
                    // New rows must originate from a contiguous decode from the
                    // seed, not a potentially incomplete open-GOP seek landing.
                    if((position[i]!=std::optional<size_t>{n-1}||(origin_required()&&!from_origin[i]))&&
                       !resolve_existing(i,n-1,request,result,origin_required())){
                        return false;
                    }
                    if(!mailbox->current(request.generation)&&!(complete_row&&i>0)){
                        return false;
                    }
                    const bool origin=from_origin[i];
                    position[i].reset();from_origin[i]=false;
                    auto* frame=dec[i]->next();
                    if(skip_append(index_only)&&i==0&&frame)frame=dec[i]->next();
                    if(append_eof(index_only)==1&&i==0)frame=nullptr;
                    if(origin_required())require(frame,"FULL_CLIP_FRAME_COUNT_MISMATCH");
                    const auto pts=checked_pts(frame,r.inputs[i].diag);++result.decoded;++worker_progress;
                    check_append_pts(i,n,pts);
                    validate_progressive_frame(frame,i);
                    row[i]={pts,pts*av_q2d(dec[i]->stream()->time_base),hw?0:luma_hash(frame),frame_duration(frame,i)};
                    if(n==target&&!index_only)retain(*set,frame,cacheable);
                    require(!origin_required()||origin,"FULL_CLIP_INDEX_CURSOR_UNVERIFIED");
                    if(complete_row&&local_proof&&dec.size()>1&&i==0&&hold_idle_after_decode.load()){
                        held_idle_generation.store(request.generation);
                        while(hold_idle_after_decode.load()&&mailbox->current(request.generation))Sleep(1);
                        hold_idle_after_decode.store(false);
                    }
                    if(verify_end(n,i)){
                        if(!mailbox->current(request.generation)&&!complete_row)return false;
                        const bool extra=dec[i]->next()!=nullptr;
                        require(!extra&&!(append_eof(index_only)==2&&i==0),"FULL_CLIP_FRAME_COUNT_MISMATCH");
                    }

                }
                const bool final=origin_required()&&n+1==total_sets;
                // An idle row, or an intact local-proof fallback origin row,
                // remains authoritative even if a new command preempts publication.
                // Preserve its physical decoder cursor; never publish a frame,
                // advance a logical position, or waive actual EOF verification.
                const bool preserve_row=complete_row;
                if(index_only&&preserve_row&&hold_idle_after_decode.load()){
                    held_idle_generation.store(request.generation);
                    while(hold_idle_after_decode.load()&&mailbox->current(request.generation))Sleep(1);
                    hold_idle_after_decode.store(false);
                }
                const bool preempted=!mailbox->current(request.generation);
                if(preempted&&!preserve_row){
                    // The next local request checks all origin cursors before bypass.
                    return false;
                }
                if(local_proof&&local_proof->get(n)){
                    try{
                        auto evidence=row;
                        if(final&&full_clip)evidence[0].duration_seconds=progressive->local_final_tail(n,evidence[0]);
                        local_proof->check_global_row(n,evidence);
                    }
                    catch(...){local_proof_fault.store(true);throw;}
                }
                if(local_proof){
                    if(local_eligible)for(size_t i=0;i<local_lanes.size();++i){
                        auto& lane=local_lanes[i];
                        if(!lane.map||row[i].pts!=lane.map->samples[lane.map->presentation[n].sample].pts){
                            local_eligible=false;local_ineligible_reason="LOCAL_MAP_GLOBAL_MISMATCH";
                            local_proof_fault.store(true);throw std::runtime_error("LOCAL_PROOF_GLOBAL_MISMATCH");
                        }
                    }
                }
                progressive->append(n,row,final);
                if(local_proof)local_proof->retire(n);
                if(preempted&&index_only&&!seal_before_seek)++idle_preempted_rows;
                // A disagreement with the authoritative prefix permanently
                // disables future provisional navigation for this open.
                if(fast_preview&&shadow_map&&row[0].pts!=shadow_map->samples[shadow_map->presentation[n].sample].pts){
                    candidate_guard.reset();shadow_map.reset();
                }
                if(!final)for(size_t i=0;i<dec.size();++i){position[i]=n;from_origin[i]=origin_required();}
                else for(size_t i=0;i<dec.size();++i)reset_navigation(i);
                if(preempted&&!index_only)return false;
            }
        }
        if(shadow&&set){
            try{
                result.shadow_matched=*shadow==shadow_evidence(set->frames.at(0).get(),hw);
                if(!result.shadow_matched)result.shadow_reason="COLD_REFERENCE_MISMATCH";
            }catch(const std::exception&){result.shadow_reason="COLD_REFERENCE_FAILURE";}
        }
        if(set&&!cacheable)set->bytes=0;
        if(!index_only)result.set=std::move(set);
        return true;
    }
    // Idle uses the same decoder worker, only at the existing contiguous
    // frontier. Never seek/replay a prefix just to warm the index. No surfaces
    // retained, no presentation, no accepted generation or playback statistics.
    std::optional<size_t> idle_target()const{
        if(!idle_index||!progressive||idle_failures.load()||hold_after_decode.load())return {};
        const auto n=progressive->size();
        const auto test_limit=idle_test_limit.load();
        if(!n||n>=total_sets||(test_limit&&n>=test_limit))return {};
        for(size_t i=0;i<dec.size();++i)
            if(position[i]!=std::optional<size_t>{n-1}||(origin_required()&&!from_origin[i]))return {};
        return n;
    }
    void enable_idle(){
        if(idle_index&&progressive&&progressive->size()<total_sets&&!idle_failures.load()){
            // A provisional seek leaves the origin decoder at the verified
            // frontier. Warm immediately but park before the displayed target:
            // PLAY can decode that real frame next rather than rewind a cursor
            // which idle indexing has already advanced past the target.
            if(fast_preview&&provisional_position)
                mailbox->enable_idle(std::chrono::milliseconds(0),provisional_position);
            else mailbox->enable_idle(std::chrono::milliseconds(300));
        }
    }
    void worker_loop(){
        while(auto work=mailbox->take_work(idle_target())){
            const auto* request=&work->request;
            NavResult result;result.request=*request;const auto started=Clock::now();
            bool cancelled=false;
            try{
                const auto target=request->ordinal;
                require(target<total_sets,"NAV_OUT_OF_RANGE");
                if(progressive){cancelled=!progressive_resolve(*request,result,work->idle);}
                else {
                // Cache contains only previously accepted complete, immutable sets.
                if(!hold_after_decode.load())result.set=cache->get(target);
                result.cache_hit=bool(result.set);
                if(result.cache_hit){
                    if(!hw)for(size_t i=0;i<dec.size();++i)
                        require(luma_hash(result.set->frames[i].get())==r.inputs[i].luma.at(target),"NAV_CACHE_LUMA_MISMATCH");
                }else{
                auto set=std::make_shared<FrameSet>();bool cacheable=true;
                for(size_t i=0;i<dec.size();++i){
                    result.input=static_cast<int>(i);
                    if(!mailbox->current(request->generation)){cancelled=true;break;}
                    auto* frame=resolve_existing(i,target,*request,result);
                    if(!frame){cancelled=true;break;}
                    retain(*set,frame,cacheable);
                    if(cancelled)break;
                }
                if(!cacheable)set->bytes=0;
                if(!cancelled)result.set=std::move(set);
                }
                }
            }catch(const std::exception& e){result.error=e.what();}
            catch(...){result.error="NAV_UNKNOWN_WORKER_ERROR";}
            // Cursor coordinates are worker-owned and invalidated BEFORE any
            // unverified decode. A cancelled publication does not invalidate
            // an already verified physical cursor or committed index row.
            if(!result.error.empty()){for(auto& p:position)p.reset();std::fill(from_origin.begin(),from_origin.end(),false);}
            if(work->idle){
                idle_decode_work.fetch_add(result.decoded);
                if(!result.error.empty()){
                    // An independent expected row/tail mismatch is fatal even
                    // with no local proof. Do not park silently on a corrupt prefix.
                    if(!append_pts.empty()&&(result.error=="FULL_CLIP_FRAME_COUNT_MISMATCH"||
                       result.error.find("NAV_INDEX_SAMPLE_PTS_MISMATCH")==0||
                       result.error=="FULL_CLIP_EOF_UNVERIFIED"))
                        remember_append_fault(result.error);
                    if(local_proof&&local_proof->size())local_proof_fault.store(true);
                    ++idle_failures;
                }
                else if(!cancelled){++idle_rows;if(work->during_play)++idle_play_rows;}
                continue;
            }
            if(cancelled){mailbox->abandon();continue;}
            result.service_ms=seconds(started)*1000;
            const bool failed=!result.error.empty();
            const bool locally_proven=result.locally_verified;
            mailbox->publish(request->generation,std::move(result),failed,locally_proven);
        }
    }
    void attach(void* native){
        if(!render||state.state()!=EngineState::ready||renderer_attached())throw std::logic_error("ENGINE_ATTACH_STATE");
        auto hwnd=static_cast<HWND>(native);
        if(!hwnd||!IsWindow(hwnd))throw std::invalid_argument("ENGINE_INVALID_HWND");
        const auto& first=r.inputs.front().diag;
        r.stage="renderer_setup";
        UINT vendor=0,adapter=0,streams=0,states=0;
        if(phone_compare){
            hdr_renderer=std::make_unique<probe::hdr::Renderer>(dec.front()->gpu(),hwnd,phone_sources);
        }else if(hdr_color){
            require(first_hdr.has_value(),"HDR_FIRST_FRAME_MISSING");
            hdr_renderer=std::make_unique<probe::hdr::Renderer>(dec.front()->gpu(),hwnd,first.width,first.height,*hdr_color,*first_hdr);
        }else renderer=std::make_unique<NRenderer>(dec.front()->gpu(),hwnd,first.width,first.height,first.fps,
            static_cast<unsigned>(r.inputs.size()),r.preview,vendor,adapter,streams,states,first.rotation_quarters,first.phone_preview);
        r.stage="ready";
    }
    void start_range(size_t first,size_t last,bool paced){
        require_render_ready();
        if(first>last||last>=total_sets)throw std::out_of_range("ENGINE_ORDINAL_RANGE");
        // Validate transitions before changing a live generation.
        if(paced)state.play();else state.seek();
        finish_clock();
        desired=first;range_end=last;generation=mailbox->start(first,last,paced,bool(local_proof));
        issued=Clock::now();progress_at=issued;progress_count=progressive?progressive->size():0;observed_worker_progress=worker_progress.load();pending=true;clock_started=false;play_start=first;++r.requests;
        if(paced){first_play_accept_pending=true;r.play_first_accept_ms=r.play_first_present_ms=0;}
        r.stage=paced?"playback":"navigation";
    }
    bool accept(bool paced,bool drop){
            auto result=mailbox->poll();if(!result)return false;
            if(!pending||!state.active()||result->request.generation!=generation||result->request.ordinal!=desired){
                ++r.stale_results;throw std::runtime_error("NAV_STALE_RESULT");
            }
            r.active_input=result->input;
            if(!result->error.empty())throw std::runtime_error(result->error);
            require(result->set&&result->set->frames.size()==r.inputs.size(),"NAV_INCOMPLETE_SET");
            r.decode_work+=result->decoded;r.origin_replay_work+=result->origin_replayed;
            if((fast_preview||local_proof)&&result->shadow_attempted){
                ++r.cold_preview_attempts;r.cold_preview_packets+=result->shadow_packets;
                r.cold_preview_ms+=result->shadow_ms;
                if(!result->provisional&&!result->locally_verified)++r.cold_preview_fallbacks;
                r.cold_preview_reason=result->shadow_reason;
            }
            if(result->provisional){
                require(fast_preview&&!paced&&!drop,"COLD_PREVIEW_PUBLICATION_SCOPE");
                if(render){
                    std::vector<AVFrame*> frames{result->set->frames.at(0).get()};
                    try{
                        if(hdr_renderer)hdr_renderer->draw(*frames[0]);
                        else renderer->draw(frames,static_cast<UINT>(r.accepted+r.cold_preview_presented));
                    }catch(const std::exception&){
                        // No Present occurred. Retry with the authoritative
                        // worker and disable provisional rendering for this open.
                        preview_render_disabled.store(true);
                        ++r.cold_preview_fallbacks;r.cold_preview_reason="COLD_PREVIEW_RENDER_FALLBACK";
                        generation=mailbox->start(desired,desired,false);
                        issued=progress_at=Clock::now();progress_count=progressive->size();
                        observed_worker_progress=worker_progress.load();r.active_input=-1;
                        return false;
                    }
                    // Present/device failure is not a candidate rejection.
                    if(hdr_renderer)hdr_renderer->present(false);else renderer->present(false);
                    ++r.cold_preview_presented;
                }
                provisional_position=desired;++r.cold_preview_accepted;
                if(result->candidate_continuation)++r.cold_preview_continuations;
                pending=false;r.active_input=-1;
                return true;
            }
            if(result->shadow_attempted&&!fast_preview&&!local_proof){
                ++r.shadow_attempts;r.shadow_packets+=result->shadow_packets;r.shadow_ms+=result->shadow_ms;
                if(result->shadow_matched)++r.shadow_matches;else ++r.shadow_fallbacks;
                r.shadow_reason=result->shadow_reason;
            }
            if(local_proof&&result->shadow_attempted&&!result->locally_verified)++r.local_proof_fallbacks;
            if(paced)++r.play_sets;
            if(drop){++r.play_dropped;}
            else {
                if(render){
                    std::vector<AVFrame*> frames;for(const auto& f:result->set->frames)frames.push_back(f.get());
                    try{
                        if(hdr_renderer)hdr_renderer->draw(frames);
                        else renderer->draw(frames,static_cast<UINT>(r.accepted+r.cold_preview_presented));
                    }catch(const std::exception&){
                        if(!result->locally_verified)throw;
                        preview_render_disabled.store(true);
                        ++r.local_proof_fallbacks;r.cold_preview_reason="LOCAL_RENDER_FALLBACK";
                        if(paced){--r.play_sets;finish_clock();clock_started=false;play_start=desired;}
                        generation=mailbox->start(desired,range_end,paced,false);
                        issued=progress_at=Clock::now();progress_count=progressive->size();
                        observed_worker_progress=worker_progress.load();r.active_input=-1;
                        return false;
                    }
                    if(hdr_renderer)hdr_renderer->present(paced);else renderer->present(paced);
                    ++r.accepted_present;
                    if(fast_preview||local_proof)verified_render_ready.store(true);
                }
                if(paced){
                    ++r.play_accepted;if(render)++r.play_presented;
                    if(first_play_accept_pending){
                        r.play_first_accept_ms=seconds(issued)*1000;
                        if(render)r.play_first_present_ms=r.play_first_accept_ms;
                        first_play_accept_pending=false;
                    }
                }
                if(!hw)r.sw_luma_checks+=r.inputs.size();
                if(result->cache_hit)++r.cache_hits;
                cache->put(desired,result->set->bytes,result->set);
                if(!paced){
                    const auto ms=seconds(issued)*1000;add(r.latency,ms);
                    if(result->cache_hit)add(r.cached,ms);else add(r.uncached,ms);
                    if(state.position()&&desired==*state.position()+1)add(r.forward,ms);
                    else if(state.position()&&*state.position()>0&&desired+1==*state.position())add(r.backward,ms);
                    else add(r.jump,ms);
                }
                if(result->locally_verified){++r.local_proof_accepted;if(result->candidate_continuation)++r.local_proof_continuations;}
                state.commit(desired);provisional_position.reset();++r.accepted;
                if(r.accepted_ordinals.size()<128)r.accepted_ordinals.push_back(desired);
            }
            if(desired==range_end)pending=false;else ++desired;
            r.active_input=-1;return true;
    }
    std::optional<double> relative_time(size_t ordinal,size_t origin)const{
        if(progressive){
            if(auto relative=progressive->relative(ordinal,origin))return relative;
            if(!local_proof)return std::nullopt;
            const auto a=sample_at(ordinal),b=sample_at(origin);
            if(a&&b)return a->seconds-b->seconds;
            return std::nullopt;
        }
        return (r.inputs[0].index.at(ordinal)-r.inputs[0].index.at(origin))*first_time_base;
    }
    std::optional<probe::IndexedSample> sample_at(size_t ordinal)const{
        if(ordinal<progressive->size())return progressive->at(ordinal,0);
        if(local_proof){
            if(auto sample=local_proof->get(ordinal))return sample;
            // A global append may have retired the sparse row between reads.
            if(ordinal<progressive->size())return progressive->at(ordinal,0);
        }
        return std::nullopt;
    }
    double service(){
        check_append_fault();
        require(!local_proof_fault.load(),"LOCAL_PROOF_GLOBAL_MISMATCH");
        require(!worker_failed.load(),"ENGINE_WORKER_UNEXPECTED");
        if(state.state()==EngineState::seeking){
            if(!accept(false,false)){
                require(request_live(),"NAV_REQUEST_TIMEOUT");return .001;
            }
            state.finish_seek();enable_idle();return 0;
        }
        if(state.state()!=EngineState::playing)return .01;
        if(!pending){
            auto tail=period;
            if(full_clip||phone_compare){
                const auto sample=sample_at(range_end);
                require(sample.has_value(),"NAV_PLAY_END_PROOF_MISSING");
                if(sample->duration_seconds>0)tail=sample->duration_seconds;

            }
            const double finish=relative_time(range_end,play_start).value()+tail;
            const double remaining=finish-seconds(epoch);
            if(remaining>0)return std::min(.01,remaining);
            finish_clock();state.finish_play();if(local_proof)enable_idle();return 0;
        }
        if(!clock_started){
            const auto need=std::min<size_t>(r.queue_depth,range_end-desired+1);
            if(mailbox->size()<need&&!mailbox->failed()){
                require(request_live(),"NAV_PREFILL_TIMEOUT");return .002;
            }
            r.play_prefill_ms+=seconds(issued)*1000;epoch=Clock::now();clock_started=true;
        }
        const auto deadline=relative_time(desired,play_start);
        const double elapsed=seconds(epoch);
        if(!deadline){
            if(mailbox->failed()){accept(true,false);return 0;}
            require((full_clip||phone_compare)?request_live():elapsed-(desired-play_start)*period<30,"NAV_PLAYBACK_TIMEOUT");
            ++r.play_empty_waits;return .001;
        }
        const double target=*deadline;
        if(elapsed<target)return std::min(.01,target-elapsed);
        if(!mailbox->size()){
            ++r.play_empty_waits;require(elapsed-target<30,"NAV_PLAYBACK_TIMEOUT");return .001;
        }
        bool late=elapsed-target>=period;
        if(full_clip||phone_compare){
            // A camera timestamp gap is not an engine drop. Drop only when
            // the next actual frame deadline is already due. Last frame held.
            const auto next=relative_time(desired+1,play_start);
            late=next&&elapsed>=*next;
        }
        accept(true,render&&late);return 0;
    }
};
NativeEngine::NativeEngine():impl_(std::make_unique<Impl>()){}
NativeEngine::~NativeEngine() noexcept{
    try{impl_->release();}catch(...){}
}
void NativeEngine::open(const EngineOptions& options){
    auto& i=*impl_;i.check_owner();
    if(i.state.state()!=EngineState::closed)throw std::logic_error("ENGINE_ALREADY_OPEN");
    try{i.open_resources(options);}
    catch(const std::exception& e){
        // Preserve original failure diagnostics, never mask with cleanup.
        i.r.error=e.what();i.r.completed=false;
        try{i.release();}catch(...){}
        i.state.fault();throw;
    }
}
void NativeEngine::attach_renderer(void* hwnd){
    auto& i=*impl_;i.check_owner();
    try{i.attach(hwnd);}catch(const std::logic_error&){throw;}
    catch(const std::exception& e){i.mark_fault(e.what());throw;}
}
void NativeEngine::seek(size_t ordinal){
    auto& i=*impl_;i.check_owner();i.start_range(ordinal,ordinal,false);
}
void NativeEngine::play(){
    auto& i=*impl_;i.check_owner();i.require_render_ready();
    if(i.state.state()==EngineState::playing)return;
    // Playback from a provisional preview starts by authoritatively
    // decoding that ordinal again. Never skip the provisional target.
    const auto verified_next=i.state.next_play_ordinal(i.total_sets);
    const size_t first=i.provisional_position.value_or(verified_next);
    i.start_range(first,i.total_sets-1,true);
}
void NativeEngine::pause(){
    auto& i=*impl_;i.check_owner();i.state.require_operational();
    if(i.state.active()){i.cancel_work();i.state.pause();i.enable_idle();}
}
void NativeEngine::stop(){
    auto& i=*impl_;i.check_owner();i.state.require_operational();
    i.cancel_work();i.cache->clear();i.provisional_position.reset();i.state.stop();
}
void NativeEngine::close(){
    auto& i=*impl_;i.check_owner();
    if(i.state.state()==EngineState::closed)return;
    try{i.release();}catch(const std::exception& e){
        if(i.r.error.empty())i.r.error=e.what();i.r.completed=false;throw;
    }
}
double NativeEngine::tick(){
    auto& i=*impl_;i.check_owner();i.state.require_operational();
    try{return i.service();}catch(const std::exception& e){i.mark_fault(e.what());throw;}
}
EngineSnapshot NativeEngine::snapshot()const{
    auto& i=*impl_;i.check_owner();EngineSnapshot s;
    s.state=i.state.state();s.error=i.r.error;
    if(s.state==EngineState::closed)return s;
    s.position=i.state.position();s.provisional_position=i.provisional_position;
    if(i.local_proof){
        s.locally_verified_sets=i.local_proof->size();
        s.locally_verified_position=s.position&&*s.position>=i.progressive->size()&&i.local_proof->get(*s.position).has_value();
    }
    if(i.pending)s.target=i.desired;
    s.indexed_sets=i.progressive?i.progressive->size():i.r.indexed;
    if(s.locally_verified_position&&s.position&&*s.position<s.indexed_sets)s.locally_verified_position=false;
    s.indexed_gap_reads=i.indexed_gap_reads.load();s.origin_reopens=i.origin_reopens.load();s.origin_seals=i.origin_seals.load();
    s.expected_sets=i.total_sets;s.container_sets=i.r.container_sets;s.generation=i.generation;s.accepted=i.r.accepted;
    s.play_sets=i.r.play_sets;s.play_accepted=i.r.play_accepted;s.play_presented=i.r.play_presented;s.play_dropped=i.r.play_dropped;
    s.queue_peak_sets=i.mailbox?i.mailbox->peak():i.r.queue_peak;s.play_wall_s=i.r.play_wall;s.error=i.r.error;s.renderer_attached=i.renderer_attached();
    s.idle_index_pending=i.idle_index&&(s.state==EngineState::paused||(i.local_proof&&s.state==EngineState::ended))&&s.indexed_sets<s.expected_sets&&!i.idle_failures.load()
        &&(!i.fast_preview||!s.provisional_position||s.indexed_sets<*s.provisional_position);
    if((i.local_proof_fault.load()||i.append_pts_fault.load())&&(s.state==EngineState::paused||s.state==EngineState::ended))s.idle_index_pending=true;
    s.aligned_count=i.aligned_count;s.aligned_start=i.aligned_start;s.aligned_seed_seconds=i.aligned_seed_seconds;
    if(!i.r.inputs.empty()){
        auto& d=i.r.inputs.front().diag;const auto extent=probe::display_extent(d.width,d.height,d.phone_preview?d.rotation_quarters:0);
        s.width=extent.width;s.height=extent.height;s.fps=d.fps;
        if(i.phone_compare&&!i.phone_sources.empty()){
            std::vector<probe::DisplayExtent> extents;
            for(const auto& source:i.phone_sources)
                extents.push_back(probe::display_extent(source.width,source.height,source.input.rotation));
            const auto layout=probe::phone_layout(extents);
            s.width=layout.cell_width*layout.columns;s.height=layout.cell_height*layout.rows;
        }
    }
    return s;
}
std::string NativeEngine::diagnostics_json()const{
    auto& i=*impl_;i.check_owner();i.collect_stats();i.collect_progress();return i.r.json();
}
void ProbeAccess::configure(NativeEngine& e,bool interactive,bool playback){
    auto& i=*e.impl_;i.check_owner();if(i.state.state()!=EngineState::closed)throw std::logic_error("ENGINE_ALREADY_OPEN");
    i.diag_interactive=interactive;i.diag_playback=playback;
    i.r.interactive=interactive;i.r.playback=playback;
}
void ProbeAccess::cancel_test_arm(NativeEngine& e){auto& i=*e.impl_;i.check_owner();i.held_generation.store(0);i.hold_after_decode.store(true);}
bool ProbeAccess::cancel_test_held(const NativeEngine& e){auto& i=*e.impl_;i.check_owner();return i.held_generation.load()==i.generation;}
void ProbeAccess::cancel_test_finish(NativeEngine& e){
    auto& i=*e.impl_;i.check_owner();require(i.held_generation.load()==i.generation,"NAV_CANCEL_TEST_NOT_HELD");
    e.pause();require(!i.mailbox->poll(),"NAV_CANCELLED_RESULT");i.r.inflight_cancel_verified=true;
}
#ifdef PIXELSCOPE_RECOVERY_TEST_HOOKS
void ProbeAccess::append_eof_for_test(NativeEngine& e,unsigned mode,bool idle_only){
    auto& i=*e.impl_;i.check_owner();require(mode<=2,"TEST_EOF_MODE");i.append_fault_idle_only.store(idle_only);i.append_eof_for_test.store(mode);
}
void ProbeAccess::skip_append_for_test(NativeEngine& e,bool enabled,bool idle_only){
    auto& i=*e.impl_;i.check_owner();i.append_fault_idle_only.store(idle_only);i.skip_append_for_test.store(enabled);
}
void ProbeAccess::deny_navigation_for_test(NativeEngine& e,bool enabled){
    auto& i=*e.impl_;i.check_owner();i.deny_navigation_for_test.store(enabled);
}
void ProbeAccess::skip_indexed_for_test(NativeEngine& e,bool enabled){
    auto& i=*e.impl_;i.check_owner();i.skip_indexed_for_test.store(enabled);
}
void ProbeAccess::force_origin_reopen_for_test(NativeEngine& e,bool enabled){
    auto& i=*e.impl_;i.check_owner();i.force_origin_reopen.store(enabled);
}
#endif
void ProbeAccess::arm_idle_preempt(NativeEngine& e){
    auto& i=*e.impl_;i.check_owner();i.held_idle_generation.store(0);i.hold_idle_after_decode.store(true);
}
bool ProbeAccess::idle_preempt_held(const NativeEngine& e){
    auto& i=*e.impl_;i.check_owner();return i.held_idle_generation.load()==i.generation;
}
void ProbeAccess::play_range(NativeEngine& e,size_t first,size_t last){auto& i=*e.impl_;i.check_owner();i.start_range(first,last,true);}
void ProbeAccess::reset_play_metrics(NativeEngine& e){
    auto& i=*e.impl_;i.check_owner();
    i.r.play_sets=i.r.play_accepted=i.r.play_presented=i.r.play_dropped=i.r.play_empty_waits=0;i.r.play_wall=i.r.play_prefill_ms=i.r.play_first_accept_ms=i.r.play_first_present_ms=0;
}
void ProbeAccess::mark_resume(NativeEngine& e,bool verified){e.impl_->check_owner();e.impl_->r.resume_verified=verified;}
void ProbeAccess::evaluate_playback(NativeEngine& e){
    auto& i=*e.impl_;i.check_owner();auto& r=i.r;const auto& first=r.inputs.front().diag;
    r.play_complete=r.play_sets==r.indexed&&r.play_accepted+r.play_dropped==r.play_sets;
    require(r.play_complete,"NAV_PLAY_ACCOUNTING");
    r.play_target=i.render&&!r.preview&&first.width==3840&&first.height==2160&&r.requested_seconds>=60&&r.resume_verified&&
        r.play_wall>=r.requested_seconds-.001&&r.play_dropped==0&&
        std::abs(r.play_presented/r.play_wall-first.fps)<=first.fps*.005;
}
void ProbeAccess::complete(NativeEngine& e){auto& i=*e.impl_;i.check_owner();i.r.completed=true;i.r.stage="complete";}
void ProbeAccess::record_error(NativeEngine& e,const std::string& error){auto& i=*e.impl_;i.check_owner();if(i.r.error.empty())i.r.error=error;i.r.completed=false;}
void ProbeAccess::mark_lifecycle(NativeEngine& e,unsigned cycles,unsigned rejected,bool recovered,bool close_inflight,double stop_ms,double close_ms){
    auto& i=*e.impl_;i.check_owner();i.r.lifecycle=true;i.r.lifecycle_cycles=cycles;i.r.lifecycle_rejections=rejected;
    i.r.failed_open_recovered=recovered;i.r.close_inflight_verified=close_inflight;
    i.r.lifecycle_stop_max_ms=stop_ms;i.r.lifecycle_close_max_ms=close_ms;
    i.r.lifecycle_verified=cycles>0&&rejected>=cycles*2&&recovered&&close_inflight;
    require(i.r.lifecycle_verified,"ENGINE_LIFECYCLE_ACCOUNTING");
}
} // namespace pixelscope::video

void pixelscope::video::ProbeAccess::limit_idle_for_test(NativeEngine& e,std::size_t limit){
    auto& i=*e.impl_;i.check_owner();i.idle_test_limit.store(limit);
}
