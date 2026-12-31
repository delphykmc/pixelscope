#pragma once
#include "win_wait.hpp"
#include "display_rotation.hpp"
#include <cstring>
#include <windows.h>
#include <d3d11.h>
#include <dxgi1_2.h>
#include <wrl/client.h>
#include <psapi.h>
extern "C" {
#include <libavcodec/avcodec.h>
#include <libavformat/avformat.h>
#include <libavutil/hwcontext.h>
#include <libavutil/hwcontext_d3d11va.h>
#include <libavutil/log.h>
#include <libavutil/pixdesc.h>
#include <libavutil/display.h>
}
#include <algorithm>
#include <chrono>
#include <cstdint>
#include <iomanip>
#include <functional>
#include <iostream>
#include <memory>
#include <optional>
#include <set>
#include <string>
#include <utility>
#include <vector>

using Microsoft::WRL::ComPtr;
using Clock = std::chrono::steady_clock;
using Time = Clock::time_point;
static double seconds(Time start, Time end = Clock::now()) {
    return std::chrono::duration<double>(end - start).count();
}
static void require(bool ok, const char* msg) {
    if (!ok) throw std::runtime_error(msg);
}
static void hr(HRESULT result, const char* operation) {
    if (FAILED(result)) {
        std::cerr << operation << " HRESULT=0x" << std::hex
                  << static_cast<unsigned long>(result) << std::dec << '\n';
        throw std::runtime_error(operation);
    }
}
static void av(int result, const char* operation) {
    if (result < 0) {
        std::cerr << operation << " FFmpeg error=" << result << '\n';
        throw std::runtime_error(operation);
    }
}
static std::string utf8(const wchar_t* path) {
    int n = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, path, -1,
                                nullptr, 0, nullptr, nullptr);
    require(n > 1, "invalid input path");
    std::string s(static_cast<size_t>(n), '\0');
    require(WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, path, -1,
                                s.data(), n, nullptr, nullptr) == n, "path conversion");
    s.pop_back();
    return s;
}
struct FormatDelete { void operator()(AVFormatContext* p) const { avformat_close_input(&p); } };
struct CodecDelete { void operator()(AVCodecContext* p) const { avcodec_free_context(&p); } };
struct PacketDelete { void operator()(AVPacket* p) const { av_packet_free(&p); } };
struct FrameDelete { void operator()(AVFrame* p) const { av_frame_free(&p); } };
static AVPixelFormat hardware_format(AVCodecContext*, const AVPixelFormat* formats) {
    for (; *formats != AV_PIX_FMT_NONE; ++formats)
        if (*formats == AV_PIX_FMT_D3D11) return *formats;
    return AV_PIX_FMT_NONE; // Never silently benchmark software as hardware.
}
// Retain observations across exceptions; output only scalar/non-path data.
static std::optional<unsigned> display_quarter_bytes(const uint8_t* bytes,size_t size){
    if(!bytes||size<9*sizeof(int32_t))return {};
    std::array<int32_t,9> m{};
    std::memcpy(m.data(),bytes,sizeof(m));
    return probe::display_quarter(m);
}
static bool frame_rotation_matches(const AVFrame& frame,unsigned quarter,bool allow){
    const auto* side=av_frame_get_side_data(&frame,AV_FRAME_DATA_DISPLAYMATRIX);
    if(!side)return true;
    return allow&&display_quarter_bytes(side->data,side->size)==quarter;
}
static bool hdr_preview_compatible(const AVCodecParameters& p) {
    return (p.color_trc==AVCOL_TRC_ARIB_STD_B67||p.color_trc==AVCOL_TRC_SMPTE2084)
        &&p.color_space==AVCOL_SPC_BT2020_NCL&&p.color_primaries==AVCOL_PRI_BT2020
        &&p.codec_id==AV_CODEC_ID_HEVC;
}
struct Diagnostics {
    std::string codec, pix_fmt, transfer, primaries, matrix;
    int width = 0, height = 0;
    double fps = 0, duration_s = 0, rotation = 0;
    bool rotation_known = false, allow_vfr = false, hdr_preview = false, phone_preview = false;
    unsigned rotation_quarters = 0;
    std::vector<std::string> reasons;
    std::vector<uint64_t> violations;
    uint64_t samples = 0, violation_count = 0;
    double first = 0, last = 0, min_gap = 0, max_gap = 0;
    void reason(const std::string& r) {
        if (std::find(reasons.begin(), reasons.end(), r) == reasons.end()) reasons.push_back(r);
    }
    void observe(double pts) {
        if (!samples) first = pts;
        else {
            const double delta = pts - last;
            if (samples == 1) min_gap = max_gap = delta;
            else { min_gap = std::min(min_gap, delta); max_gap = std::max(max_gap, delta); }
            if (delta <= 0 || (fps > 0 && (std::abs(delta * fps - 1) > 0.15 ||
                     std::abs((pts - first) * fps - samples) > 0.15))) {
                ++violation_count;
                if (violations.size() < 256) violations.push_back(samples);
            }
        }
        last = pts; ++samples;
    }
    static void string(const std::string& value, std::ostream& out=std::cout) {
        out << '"';
        for (unsigned char c : value) {
            if (c == '"' || c == 92) out << char(92) << static_cast<char>(c);
            else if (c >= 32 && c < 127) out << static_cast<char>(c);
            else out << '?';
        }
        out << '"';
    }
    void fields(std::ostream& out=std::cout) const {
        out << ",\n  \"codec\": "; string(codec,out);
        out << ",\n  \"pix_fmt\": "; string(pix_fmt,out);
        out << ",\n  \"color_transfer\": "; string(transfer,out);
        out << ",\n  \"color_primaries\": "; string(primaries,out);
        out << ",\n  \"color_space\": "; string(matrix,out);
        out << ",\n  \"source_duration_s\": ";
        if (duration_s > 0) out << duration_s; else out << "null";
        out << ",\n  \"rotation_deg\": ";
        if (rotation_known) out << rotation; else out << "null";
        out << ",\n  \"hdr_preview\": " << hdr_preview
            << ",\n  \"allow_vfr\": " << allow_vfr
                  << ",\n  \"pts_sample_count\": " << samples
                  << ",\n  \"min_pts_interval_ms\": ";
        if (samples > 1) out << min_gap * 1000; else out << "null";
        out << ",\n  \"max_pts_interval_ms\": ";
        if (samples > 1) out << max_gap * 1000; else out << "null";
        out << ",\n  \"pts_violation_count\": " << violation_count
                  << ",\n  \"violation_frame_indices\": [";
        for (size_t i = 0; i < violations.size(); ++i) {
            if (i) out << ',';
            out << violations[i];
        }
        out << "],\n  \"rejected_reasons\": [";
        for (size_t i = 0; i < reasons.size(); ++i) {
            if (i) out << ',';
            string(reasons[i],out);
        }
        out << ']';
    }
};
class Decoder {
    std::unique_ptr<AVFormatContext, FormatDelete> format_;
    std::unique_ptr<AVCodecContext, CodecDelete> codec_;
    std::unique_ptr<AVPacket, PacketDelete> packet_{av_packet_alloc()};
    std::unique_ptr<AVFrame, FrameDelete> frame_{av_frame_alloc()};
    bool hw_, flushing_ = false;
    int stream_ = -1;
public:
    Decoder(const std::string& path, bool hw, bool render, int duration, Diagnostics& diag, AVBufferRef* shared_device = nullptr, int extra_hw_frames = 0, bool allow_phone_preview = false) : hw_(hw) {
        require(packet_ && frame_, "packet/frame allocation");
        AVFormatContext* raw = nullptr;
        int result = avformat_open_input(&raw, path.c_str(), nullptr, nullptr);
        format_.reset(raw);
        av(result, "open input");
        av(avformat_find_stream_info(format_.get(), nullptr), "stream info");
        const AVCodec* decoder = nullptr;
        stream_ = av_find_best_stream(format_.get(), AVMEDIA_TYPE_VIDEO, -1, -1, &decoder, 0);
        av(stream_, "find video stream");
        const auto* par = stream()->codecpar;
        auto name = [](const char* p) { return p ? p : "unknown"; };
        diag.codec = name(avcodec_get_name(par->codec_id));
        diag.pix_fmt = name(av_get_pix_fmt_name(static_cast<AVPixelFormat>(par->format)));
        diag.transfer = name(av_color_transfer_name(par->color_trc));
        diag.primaries = name(av_color_primaries_name(par->color_primaries));
        diag.matrix = name(av_color_space_name(par->color_space));
        diag.width = par->width; diag.height = par->height; diag.fps = fps();
        if (stream()->duration != AV_NOPTS_VALUE)
            diag.duration_s = stream()->duration * av_q2d(stream()->time_base);
        if (diag.duration_s <= 0 && format_->duration != AV_NOPTS_VALUE)
            diag.duration_s = format_->duration / static_cast<double>(AV_TIME_BASE);
        diag.phone_preview=render&&hw&&allow_phone_preview;
        const auto* side = av_packet_side_data_get(par->coded_side_data, par->nb_coded_side_data, AV_PKT_DATA_DISPLAYMATRIX);
        if (side) {
            const auto quarter=display_quarter_bytes(side->data,side->size);
            if(quarter){
                diag.rotation_quarters=*quarter;
                diag.rotation=90.0*static_cast<double>(*quarter);
                if(diag.rotation>180)diag.rotation-=360;
                diag.rotation_known=true;
            }else if(side->size>=9*sizeof(int32_t)){
                std::array<int32_t,9> matrix{};std::memcpy(matrix.data(),side->data,sizeof(matrix));
                diag.rotation=av_display_rotation_get(matrix.data());diag.rotation_known=std::isfinite(diag.rotation);
            }
            if(render&&(!diag.phone_preview||!quarter))diag.reason("UNSUPPORTED_DISPLAY_MATRIX");
        }
        if (par->codec_id != AV_CODEC_ID_H264 && par->codec_id != AV_CODEC_ID_HEVC) diag.reason("UNSUPPORTED_CODEC");
        if (diag.width <= 0 || diag.height <= 0 ||
            (allow_phone_preview ? std::max(diag.width,diag.height)>3840||std::min(diag.width,diag.height)>2160
                                : diag.width>3840||diag.height>2160)) diag.reason("UNSUPPORTED_DIMENSIONS");
        if (!std::isfinite(diag.fps) || (diag.allow_vfr ? diag.fps < 1 || diag.fps > 120 : diag.fps < 29.9 || diag.fps > 30.1))
            diag.reason("UNSUPPORTED_NOMINAL_FPS");
        if (diag.duration_s > 0 && diag.duration_s + 0.05 < duration) diag.reason("INSUFFICIENT_CLIP_DURATION");
        if (par->field_order != AV_FIELD_UNKNOWN && par->field_order != AV_FIELD_PROGRESSIVE) diag.reason("INTERLACED");
        diag.hdr_preview = diag.phone_preview && hdr_preview_compatible(*par);
        if (render && !diag.hdr_preview && (par->color_trc == AVCOL_TRC_SMPTE2084 || par->color_trc == AVCOL_TRC_ARIB_STD_B67)) diag.reason("UNSUPPORTED_HDR_TRANSFER");
        if (render && !diag.hdr_preview && par->color_space != AVCOL_SPC_BT709 && par->color_space != AVCOL_SPC_UNSPECIFIED) diag.reason("UNSUPPORTED_COLOR_MATRIX");
        if (render && !diag.hdr_preview && par->color_primaries != AVCOL_PRI_BT709 && par->color_primaries != AVCOL_PRI_UNSPECIFIED) diag.reason("UNSUPPORTED_COLOR_PRIMARIES");
        require(diag.reasons.empty(), "metadata preflight rejected");
        require(decoder != nullptr, "no decoder");
        require(decoder->id == AV_CODEC_ID_H264 || decoder->id == AV_CODEC_ID_HEVC,
                "only H.264/HEVC supported");
        codec_.reset(avcodec_alloc_context3(decoder));
        require(codec_ != nullptr, "codec allocation");
        av(avcodec_parameters_to_context(codec_.get(), stream()->codecpar), "codec parameters");
        if (hw_) {
            bool available = false;
            for (int i = 0; const AVCodecHWConfig* config = avcodec_get_hw_config(decoder, i); ++i)
                if (config->device_type == AV_HWDEVICE_TYPE_D3D11VA &&
                    config->pix_fmt == AV_PIX_FMT_D3D11 &&
                    (config->methods & AV_CODEC_HW_CONFIG_METHOD_HW_DEVICE_CTX))
                    available = true;
            require(available, "decoder lacks D3D11VA");
            AVBufferRef* device = nullptr;
            if (shared_device) {
                device = av_buffer_ref(shared_device);
                require(device != nullptr, "shared D3D11VA device reference");
            } else {
                av(av_hwdevice_ctx_create(&device, AV_HWDEVICE_TYPE_D3D11VA, nullptr, nullptr, 0),
                   "create D3D11VA device");
            }
            codec_->hw_device_ctx = device;
            codec_->get_format = hardware_format;
            codec_->thread_count = 1; // Single hardware submission owner.
            if (extra_hw_frames > 0) codec_->extra_hw_frames = extra_hw_frames;
        }
        if(diag.allow_vfr)codec_->pkt_timebase=stream()->time_base;
        av(avcodec_open2(codec_.get(), decoder, nullptr), "open decoder");
    }
    AVStream* stream() const { return format_->streams[stream_]; }
    // MOV's public index is edit-list adjusted. It is a count prediction,
    // never a source of presentation timestamps or proof of decoder output.
    std::optional<size_t> predicted_playable_count() const {
        if(!format_->iformat||!format_->iformat->name||
           std::string(format_->iformat->name).find("mov,")!=0||
           !format_->pb||!(format_->pb->seekable&AVIO_SEEKABLE_NORMAL))return std::nullopt;
        const auto count=stream()->nb_frames;
        const int entries=avformat_index_get_entries_count(stream());
        if(count<=0||count>18000||entries!=count)return std::nullopt;
        std::set<int64_t> positions;
        std::optional<int64_t> previous;
        size_t playable=0;
        for(int i=0;i<entries;++i){
            const auto* entry=avformat_index_get_entry(stream(),i);
            if(!entry||entry->pos<0||entry->size<=0||entry->timestamp==AV_NOPTS_VALUE||
                (previous&&entry->timestamp<=*previous)||!positions.insert(entry->pos).second)return std::nullopt;
            previous=entry->timestamp;
            if(!(entry->flags&AVINDEX_DISCARD_FRAME))++playable;
        }
        if(!playable||static_cast<size_t>(count)-playable>2)return std::nullopt;
        return playable;
    }
    int64_t earliest_seek_pts(int64_t first) const {
        // MOV keyframe lookup uses decode timestamps; first displayed PTS may
        // be after an edit-list preroll keyframe. Use the earliest indexed DTS.
        const auto* entry=avformat_index_get_entry(stream(),0);
        if(entry&&entry->timestamp!=AV_NOPTS_VALUE)first=std::min(first,entry->timestamp);
        if(stream()->start_time!=AV_NOPTS_VALUE)first=std::min(first,stream()->start_time);
        return first;
    }
    double fps() const { return av_q2d(av_guess_frame_rate(format_.get(), stream(), nullptr)); }
    AVBufferRef* device_ref() const { return codec_->hw_device_ctx; }
    AVD3D11VADeviceContext* gpu() const {
        auto* context = reinterpret_cast<AVHWDeviceContext*>(codec_->hw_device_ctx->data);
        return static_cast<AVD3D11VADeviceContext*>(context->hwctx);
    }
    // Call only on the exclusive decoder owner, after releasing old queued
    // frames. Timestamp is in this stream's time base, not microseconds.
    bool seek_to_pts(int64_t pts) {
        av_frame_unref(frame_.get());av_packet_unref(packet_.get());
        if(av_seek_frame(format_.get(),stream_,pts,AVSEEK_FLAG_BACKWARD)<0)return false;
        avcodec_flush_buffers(codec_.get());flushing_=false;return true;
    }
    // A MOV timestamp seek is not equivalent to a cold demux OPEN (edit
    // lists, discard preroll and reordered HEVC output). Replace both
    // contexts on the exclusive decode worker, retaining the SAME device.
    // Old AVFrame clones own their buffers independently of the old codec.
    void reopen_origin(const std::string& path,bool render,Diagnostics& diag,int extra_hw_frames) {
        Decoder fresh(path,hw_,render,0,diag,device_ref(),extra_hw_frames,true);
        require(av_cmp_q(stream()->time_base,fresh.stream()->time_base)==0&&
            stream()->codecpar->codec_id==fresh.stream()->codecpar->codec_id&&
            stream()->codecpar->width==fresh.stream()->codecpar->width&&
            stream()->codecpar->height==fresh.stream()->codecpar->height,
            "NAV_ORIGIN_REOPEN_SOURCE_MISMATCH");
        format_.swap(fresh.format_);codec_.swap(fresh.codec_);
        packet_.swap(fresh.packet_);frame_.swap(fresh.frame_);
        std::swap(stream_,fresh.stream_);std::swap(flushing_,fresh.flushing_);
    }
    AVFrame* current_frame() const noexcept { return frame_.get(); }
    AVFrame* next(const std::function<void()>* checkpoint=nullptr,
                  const std::function<void(const AVPacket&)>* observe_packet=nullptr) {
        av_frame_unref(frame_.get());
        for (;;) {
            if(checkpoint)(*checkpoint)();
            int result = avcodec_receive_frame(codec_.get(), frame_.get());
            if (result == 0) {
                require(!hw_ || frame_->format == AV_PIX_FMT_D3D11, "hardware format not delivered");
                require(hw_ || frame_->format != AV_PIX_FMT_D3D11, "unexpected hardware frame");
                require(!(frame_->flags & AV_FRAME_FLAG_CORRUPT), "corrupt frame");
                return frame_.get();
            }
            if (result == AVERROR_EOF) return nullptr;
            require(result == AVERROR(EAGAIN) && !flushing_, "decoder receive failure");
            for (;;) {
                if(checkpoint)(*checkpoint)();
                result = av_read_frame(format_.get(), packet_.get());
                if (result == AVERROR_EOF) {
                    av(avcodec_send_packet(codec_.get(), nullptr), "flush decoder");
                    flushing_ = true;
                    break;
                }
                av(result, "read packet");
                if (packet_->stream_index == stream_) {
                    if(observe_packet)(*observe_packet)(*packet_);
                    result = avcodec_send_packet(codec_.get(), packet_.get());
                    av_packet_unref(packet_.get());
                    av(result, "send packet");
                    break;
                }
                av_packet_unref(packet_.get());
            }
        }
    }
};
struct Window {
    HWND handle = nullptr;
    bool closed = false, paused = false;
    bool navigation_enabled=false;
    std::vector<WPARAM> navigation_keys;
    static LRESULT CALLBACK proc(HWND hwnd, UINT msg, WPARAM w, LPARAM l) {
        if (msg == WM_NCCREATE) {
            auto* cs = reinterpret_cast<CREATESTRUCTW*>(l);
            SetWindowLongPtrW(hwnd, GWLP_USERDATA, reinterpret_cast<LONG_PTR>(cs->lpCreateParams));
        }
        auto* self = reinterpret_cast<Window*>(GetWindowLongPtrW(hwnd, GWLP_USERDATA));
        if (self) {
            if (msg == WM_CLOSE || (msg == WM_KEYDOWN && w == VK_ESCAPE)) {
                self->closed = true;
                return 0;
            }
            if (self->navigation_enabled && msg == WM_KEYDOWN &&
                (w==VK_LEFT||w==VK_RIGHT||w==VK_PRIOR||w==VK_NEXT||w==VK_HOME||w==VK_END)) {
                self->navigation_keys.push_back(w); return 0;
            }
            if (msg == WM_KEYDOWN && w == VK_SPACE && !(l & (1L << 30))) {
                self->paused = !self->paused;
                return 0;
            }
        }
        return DefWindowProcW(hwnd, msg, w, l);
    }
    Window(int width, int height, const wchar_t* title = L"PixelScope Video Probe | Space: pause | Esc: close") {
        WNDCLASSW cls{};
        cls.lpfnWndProc = proc;
        cls.hInstance = GetModuleHandleW(nullptr);
        cls.lpszClassName = L"PixelScopeVideoProbe";
        cls.hCursor = LoadCursorW(nullptr, IDC_ARROW);
        require(RegisterClassW(&cls) != 0, "register window");
        const DWORD style = WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX;
        RECT rect{0, 0, width, height};
        require(AdjustWindowRect(&rect, style, FALSE) != 0, "window rect");
        handle = CreateWindowExW(0, cls.lpszClassName, title,
                                 style, CW_USEDEFAULT, CW_USEDEFAULT, rect.right - rect.left,
                                 rect.bottom - rect.top, nullptr, nullptr, cls.hInstance, this);
        require(handle != nullptr, "create window");
        ShowWindow(handle, SW_SHOW);
    }
    ~Window() { if (handle) DestroyWindow(handle); }
    void pump() {
        MSG msg{};
        while (PeekMessageW(&msg, nullptr, 0, 0, PM_REMOVE)) {
            if (msg.message == WM_QUIT) closed = true;
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
    }
};
class ContextLock {
    AVD3D11VADeviceContext* gpu_;
public:
    explicit ContextLock(AVD3D11VADeviceContext* gpu) : gpu_(gpu) {
        gpu_->lock(gpu_->lock_ctx);
    }
    ~ContextLock() { gpu_->unlock(gpu_->lock_ctx); }
    ContextLock(const ContextLock&) = delete;
    ContextLock& operator=(const ContextLock&) = delete;
};
static void drain_gpu(AVD3D11VADeviceContext* gpu) {
    ComPtr<ID3D11Query> fence;
    D3D11_QUERY_DESC query{D3D11_QUERY_EVENT, 0};
    hr(gpu->device->CreateQuery(&query, &fence), "GPU completion query");
    {
        ContextLock lock(gpu);
        gpu->device_context->End(fence.Get());
        gpu->device_context->Flush();
    }
    auto start = Clock::now();
    for (;;) {
        HRESULT result;
        {
            ContextLock lock(gpu);
            result = gpu->device_context->GetData(fence.Get(), nullptr, 0, 0);
        }
        if (result == S_OK) return;
        hr(result, "GPU completion");
        require(seconds(start) < 10, "GPU completion timeout");
        Sleep(1);
    }
}
static double cpu_seconds() {
    FILETIME create{}, exit{}, kernel{}, user{};
    require(GetProcessTimes(GetCurrentProcess(), &create, &exit, &kernel, &user) != 0,
            "process times");
    auto ticks = [](FILETIME f) {
        return (static_cast<uint64_t>(f.dwHighDateTime) << 32) | f.dwLowDateTime;
    };
    return static_cast<double>(ticks(kernel) + ticks(user)) / 1e7;
}
static uint64_t working_set() {
    PROCESS_MEMORY_COUNTERS m{};
    require(GetProcessMemoryInfo(GetCurrentProcess(), &m, sizeof(m)) != 0, "process memory");
    return m.WorkingSetSize;
}
static double percentile95(std::vector<double> values) {
    if (values.empty()) return 0;
    std::sort(values.begin(), values.end());
    return values[static_cast<size_t>(std::ceil(values.size() * 0.95)) - 1];
}
