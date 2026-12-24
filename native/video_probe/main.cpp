#include "probe_core.hpp"
class Renderer {
    AVD3D11VADeviceContext* gpu_;
    ComPtr<ID3D11Device> device_;
    ComPtr<ID3D11DeviceContext> context_;
    ComPtr<ID3D11VideoDevice> video_;
    ComPtr<ID3D11VideoContext> vc_;
    ComPtr<IDXGISwapChain1> swap_;
    ComPtr<ID3D11VideoProcessorEnumerator> enumerator_;
    ComPtr<ID3D11VideoProcessor> processor_;
    ComPtr<ID3D11VideoProcessorOutputView> output_;
    UINT width_, height_;
    DXGI_FORMAT input_format_ = DXGI_FORMAT_UNKNOWN;
public:
    unsigned vendor = 0, adapter_device = 0;
    Renderer(AVD3D11VADeviceContext* gpu, HWND hwnd, UINT width, UINT height)
        : gpu_(gpu), device_(gpu->device), context_(gpu->device_context), width_(width), height_(height) {
        ContextLock lock(gpu_);
        hr(device_.As(&video_), "video device");
        hr(context_.As(&vc_), "video context");
        ComPtr<IDXGIDevice> dxgi;
        hr(device_.As(&dxgi), "DXGI device");
        ComPtr<IDXGIAdapter> adapter;
        hr(dxgi->GetAdapter(&adapter), "DXGI adapter");
        DXGI_ADAPTER_DESC info{};
        hr(adapter->GetDesc(&info), "adapter info");
        vendor = info.VendorId; adapter_device = info.DeviceId;
        ComPtr<IDXGIFactory2> factory;
        hr(adapter->GetParent(IID_PPV_ARGS(&factory)), "DXGI factory");
        DXGI_SWAP_CHAIN_DESC1 desc{};
        desc.Width = width; desc.Height = height;
        desc.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
        desc.SampleDesc.Count = 1;
        desc.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;
        desc.BufferCount = 2;
        desc.SwapEffect = DXGI_SWAP_EFFECT_FLIP_SEQUENTIAL;
        desc.Scaling = DXGI_SCALING_STRETCH;
        desc.AlphaMode = DXGI_ALPHA_MODE_IGNORE;
        hr(factory->CreateSwapChainForHwnd(device_.Get(), hwnd, &desc, nullptr, nullptr, &swap_),
           "swap chain");
        hr(factory->MakeWindowAssociation(hwnd, DXGI_MWA_NO_ALT_ENTER), "window association");
        D3D11_VIDEO_PROCESSOR_CONTENT_DESC content{};
        content.InputFrameFormat = D3D11_VIDEO_FRAME_FORMAT_PROGRESSIVE;
        content.InputWidth = content.OutputWidth = width;
        content.InputHeight = content.OutputHeight = height;
        content.InputFrameRate = content.OutputFrameRate = {30, 1};
        content.Usage = D3D11_VIDEO_USAGE_PLAYBACK_NORMAL;
        hr(video_->CreateVideoProcessorEnumerator(&content, &enumerator_), "processor enumerator");
        hr(video_->CreateVideoProcessor(enumerator_.Get(), 0, &processor_), "video processor");
        ComPtr<ID3D11Texture2D> back;
        hr(swap_->GetBuffer(0, IID_PPV_ARGS(&back)), "back buffer");
        D3D11_VIDEO_PROCESSOR_OUTPUT_VIEW_DESC out{};
        out.ViewDimension = D3D11_VPOV_DIMENSION_TEXTURE2D;
        hr(video_->CreateVideoProcessorOutputView(back.Get(), enumerator_.Get(), &out, &output_),
           "processor output view");
        RECT rect{0, 0, static_cast<LONG>(width), static_cast<LONG>(height)};
        vc_->VideoProcessorSetStreamFrameFormat(processor_.Get(), 0, D3D11_VIDEO_FRAME_FORMAT_PROGRESSIVE);
        vc_->VideoProcessorSetStreamSourceRect(processor_.Get(), 0, TRUE, &rect);
        vc_->VideoProcessorSetStreamDestRect(processor_.Get(), 0, TRUE, &rect);
        vc_->VideoProcessorSetOutputTargetRect(processor_.Get(), TRUE, &rect);
        vc_->VideoProcessorSetStreamAutoProcessingMode(processor_.Get(), 0, FALSE);
    }
    void draw(AVFrame* frame, UINT ordinal) {
        ContextLock lock(gpu_);
        require(frame->width == static_cast<int>(width_) && frame->height == static_cast<int>(height_),
                "resolution change unsupported");
        auto* texture = reinterpret_cast<ID3D11Texture2D*>(frame->data[0]);
        auto slice = reinterpret_cast<uintptr_t>(frame->data[1]);
        require(texture != nullptr, "missing decoder texture");
        D3D11_TEXTURE2D_DESC tex{};
        texture->GetDesc(&tex);
        require(slice < tex.ArraySize, "invalid decoder slice");
        require(tex.Format == DXGI_FORMAT_NV12 || tex.Format == DXGI_FORMAT_P010, "unsupported surface format");
        if (input_format_ == DXGI_FORMAT_UNKNOWN) {
            UINT caps = 0;
            hr(enumerator_->CheckVideoProcessorFormat(tex.Format, &caps), "input format check");
            require(caps & D3D11_VIDEO_PROCESSOR_FORMAT_SUPPORT_INPUT, "unsupported processor input");
            input_format_ = tex.Format;
        }
        require(tex.Format == input_format_, "surface format changed");
        require(frame->color_trc != AVCOL_TRC_SMPTE2084 && frame->color_trc != AVCOL_TRC_ARIB_STD_B67,
                "HDR unsupported");
        require(frame->colorspace == AVCOL_SPC_BT709 || frame->colorspace == AVCOL_SPC_UNSPECIFIED,
                "only BT.709 SDR matrix supported");
        require(frame->color_primaries == AVCOL_PRI_BT709 || frame->color_primaries == AVCOL_PRI_UNSPECIFIED,
                "only BT.709 SDR primaries supported");
        require(!av_frame_get_side_data(frame, AV_FRAME_DATA_DISPLAYMATRIX), "display matrix unsupported");
        D3D11_VIDEO_PROCESSOR_COLOR_SPACE in{};
        in.YCbCr_Matrix = 1; // BT.709; unspecified defaults to BT.709, display only.
        in.Nominal_Range = frame->color_range == AVCOL_RANGE_JPEG
            ? D3D11_VIDEO_PROCESSOR_NOMINAL_RANGE_0_255
            : D3D11_VIDEO_PROCESSOR_NOMINAL_RANGE_16_235;
        D3D11_VIDEO_PROCESSOR_COLOR_SPACE out{};
        out.RGB_Range = 0;
        out.Nominal_Range = D3D11_VIDEO_PROCESSOR_NOMINAL_RANGE_0_255;
        vc_->VideoProcessorSetStreamColorSpace(processor_.Get(), 0, &in);
        vc_->VideoProcessorSetOutputColorSpace(processor_.Get(), &out);
        D3D11_VIDEO_PROCESSOR_INPUT_VIEW_DESC view{};
        view.ViewDimension = D3D11_VPIV_DIMENSION_TEXTURE2D;
        view.Texture2D.ArraySlice = static_cast<UINT>(slice);
        ComPtr<ID3D11VideoProcessorInputView> input;
        hr(video_->CreateVideoProcessorInputView(texture, enumerator_.Get(), &view, &input),
           "decoder texture input view");
        D3D11_VIDEO_PROCESSOR_STREAM stream{};
        stream.Enable = TRUE;
        stream.InputFrameOrField = ordinal;
        stream.pInputSurface = input.Get();
        hr(vc_->VideoProcessorBlt(processor_.Get(), output_.Get(), ordinal, 1, &stream), "video processor blit");
    }
    void present(bool paced) {
        HRESULT result = swap_->Present(paced ? 1 : 0, 0);
        require(result == S_OK || FAILED(result), "present not visible/accepted");
        hr(result, "present");
    }
};
static int run(const wchar_t* input, const std::wstring& mode, int duration, bool legacy_timer, Diagnostics& diag) {
    const bool paced = mode == L"play";
    const bool render = paced || mode == L"render";
    const bool hw = mode != L"sw";
    const DWORD attributes = GetFileAttributesW(input);
    require(attributes != INVALID_FILE_ATTRIBUTES && !(attributes & FILE_ATTRIBUTE_DIRECTORY),
            "input must be an existing file");
    auto opening = Clock::now();
    Decoder decoder(utf8(input), hw, render, duration, diag);
    const double fps = decoder.fps();
    probe::Timeline timeline(fps, diag.allow_vfr);
    const int width = decoder.stream()->codecpar->width, height = decoder.stream()->codecpar->height;
    require(width > 0 && height > 0 && width <= 3840 && height <= 2160, "unsupported dimensions");
    std::unique_ptr<probe::DeadlineWait> deadline_wait;
    if (paced) deadline_wait = std::make_unique<probe::DeadlineWait>(legacy_timer);
    std::unique_ptr<Window> window;
    std::unique_ptr<Renderer> renderer;
    if (render) {
        window = std::make_unique<Window>(std::min(width, 1280), std::min(height, 720));
        renderer = std::make_unique<Renderer>(decoder.gpu(), window->handle,
                                              static_cast<UINT>(width), static_cast<UINT>(height));
    }
    const double cpu_start = cpu_seconds();
    uint64_t rss_start = working_set(), rss_max = rss_start;
    auto start = Clock::now(), epoch = start, last_present = start;
    double paused_s = 0, first_ms = 0, decode_s = 0, blit_s = 0, present_s = 0;
    uint64_t decoded = 0, presented = 0, dropped = 0;
    uint64_t dropped_before_wait = 0, dropped_after_wait = 0;
    bool eof = false, closed = false, pause_used = false;
    std::vector<double> gaps, lateness, decode_ms, present_ms;
    std::vector<double> pre_wait_lateness, wait_return_lateness;
    // Single owning thread, no frame queue. FFmpeg owns a bounded codec surface
    // pool; the two-buffer flip chain owns the presentation buffers.
    auto pump = [&]() {
        if (!window) return;
        window->pump();
        if (window->paused && !window->closed) {
            pause_used = true;
            auto began_pause = Clock::now();
            while (window->paused && !window->closed) {
                Sleep(5);
                window->pump();
            }
            auto delay = Clock::now() - began_pause;
            epoch += delay;
            paused_s += std::chrono::duration<double>(delay).count();
        }
        closed = window->closed;
    };
    auto wait_until = [&](double target) {
        for (;;) {
            pump();
            const double remaining = target - seconds(epoch);
            if (closed || remaining <= 0) break;
            deadline_wait->wait(remaining);
        }
    };
    while (!timeline.covered(duration)) {
        pump();
        if (closed) break;
        auto decode_started = Clock::now();
        AVFrame* frame = decoder.next();
        const double decode_elapsed = seconds(decode_started);
        decode_s += decode_elapsed;
        if (frame) decode_ms.push_back(decode_elapsed * 1000);
        if (!frame) { eof = true; break; }
        require(frame->width == width && frame->height == height, "resolution change unsupported");
        require(!(frame->flags & AV_FRAME_FLAG_INTERLACED), "interlaced unsupported");
        if (frame->best_effort_timestamp == AV_NOPTS_VALUE) {
            ++diag.violation_count;
            if (diag.violations.size() < 256) diag.violations.push_back(diag.samples);
            throw std::runtime_error("missing timestamp");
        }
        const double raw_pts = static_cast<double>(frame->best_effort_timestamp) * av_q2d(decoder.stream()->time_base);
        diag.observe(raw_pts);
        const double pts = timeline.accept(raw_pts);
        // A gap beyond the requested window is diagnostic, not a frame to present.
        if (diag.allow_vfr && pts >= duration) break;
        ++decoded;
        if (decoded == 1) {
            first_ms = seconds(opening) * 1000;
            epoch = Clock::now();
        }
        const double before_wait = seconds(epoch);
        if (paced) {
            pre_wait_lateness.push_back(std::max(0.0, before_wait - pts) * 1000);
            wait_until(pts);
        } else pump();
        if (closed) break;
        const double after_wait = seconds(epoch);
        if (paced) wait_return_lateness.push_back(std::max(0.0, after_wait - pts) * 1000);
        const auto drop = paced ? timeline.classify_drop(before_wait, after_wait, pts)
                                : probe::DropStage::none;
        if (drop != probe::DropStage::none) {
            ++dropped;
            if (drop == probe::DropStage::before_wait) ++dropped_before_wait;
            else ++dropped_after_wait;
        } else if (render) {
            auto t = Clock::now();
            renderer->draw(frame, static_cast<UINT>(decoded - 1));
            blit_s += seconds(t);
            t = Clock::now();
            renderer->present(paced);
            auto now = Clock::now();
            present_s += seconds(t, now);
            present_ms.push_back(seconds(t, now) * 1000);
            if (presented) gaps.push_back(seconds(last_present, now) * 1000);
            if (paced) lateness.push_back(std::max(0.0, seconds(epoch, now) - pts) * 1000);
            last_present = now;
            ++presented;
        }
        if (decoded % 30 == 0) rss_max = std::max(rss_max, working_set());
    }
    if (paced && timeline.covered(duration) && !closed) wait_until(duration);
    if (hw) drain_gpu(decoder.gpu());
    const double wall = seconds(start);
    const double active = paced ? seconds(epoch) : wall - paused_s;
    const double cpu = cpu_seconds() - cpu_start;
    const uint64_t rss_end = working_set();
    rss_max = std::max(rss_max, rss_end);
    const bool completed = timeline.covered(duration) && !closed && !eof;
    const double present_fps = presented / std::max(active, 1e-9);
    const double drop_ratio = static_cast<double>(dropped) / std::max<uint64_t>(decoded, 1);
    const bool target = !diag.allow_vfr && paced && completed && !pause_used && width == 3840 && height == 2160 &&
                        active >= duration && std::abs(present_fps - fps) <= fps * 0.005 &&
                        drop_ratio <= 0.001 && duration >= 60;
    if (!completed) diag.reason(closed ? "WINDOW_CLOSED" : "EARLY_EOF");
    std::cout << std::boolalpha << std::fixed << std::setprecision(4)
              << "{\n  \"mode\": \"" << (paced ? "play" : render ? "render" : hw ? "hw" : "sw")
              << "\",\n  \"width\": " << width << ",\n  \"height\": " << height
              << ",\n  \"nominal_fps\": " << fps
              << ",\n  \"requested_media_s\": " << duration
              << ",\n  \"completed\": " << completed
              << ",\n  \"closed\": " << closed << ",\n  \"early_eof\": " << eof
              << ",\n  \"pause_used\": " << pause_used
              << ",\n  \"hw_d3d11_frames\": " << (hw ? decoded : 0)
              << ",\n  \"decoded\": " << decoded << ",\n  \"present_accepted\": " << presented
              << ",\n  \"late_dropped\": " << dropped
              << ",\n  \"timer_kind\": \"" << (deadline_wait ? deadline_wait->kind() : "not_applicable") << "\""
              << ",\n  \"late_dropped_before_wait\": " << dropped_before_wait
              << ",\n  \"late_dropped_after_wait\": " << dropped_after_wait
              << ",\n  \"unsubmitted_on_close\": " << (render ? decoded - presented - dropped : 0)
              << ",\n  \"decode_call_p95_ms\": " << percentile95(decode_ms)
              << ",\n  \"present_call_p95_ms\": " << percentile95(present_ms)
              << ",\n  \"pre_wait_lateness_p95_ms\": " << percentile95(pre_wait_lateness)
              << ",\n  \"wait_return_lateness_p95_ms\": " << percentile95(wait_return_lateness)
              << ",\n  \"drop_ratio\": " << drop_ratio
              << ",\n  \"wall_s\": " << wall << ",\n  \"active_s\": " << active
              << ",\n  \"decode_call_fps\": " << decoded / std::max(decode_s, 1e-9)
              << ",\n  \"decode_s\": " << decode_s << ",\n  \"blit_submit_s\": " << blit_s
              << ",\n  \"present_call_s\": " << present_s
              << ",\n  \"end_to_end_decode_fps\": " << decoded / std::max(active, 1e-9)
              << ",\n  \"accepted_present_fps\": " << present_fps
              << ",\n  \"present_gap_p95_ms\": " << percentile95(gaps)
              << ",\n  \"present_return_lateness_p95_ms\": " << percentile95(lateness)
              << ",\n  \"first_decoded_frame_ms\": " << first_ms
              << ",\n  \"process_cpu_core_equivalents\": " << cpu / std::max(wall, 1e-9)
              << ",\n  \"working_set_start_bytes\": " << rss_start
              << ",\n  \"working_set_sampled_max_bytes\": " << rss_max
              << ",\n  \"working_set_end_bytes\": " << rss_end
              << ",\n  \"cpu_readback_calls\": 0"
              << ",\n  \"adapter_vendor_id\": " << (renderer ? renderer->vendor : 0)
              << ",\n  \"adapter_device_id\": " << (renderer ? renderer->adapter_device : 0)
              << ",\n  \"ffmpeg_avcodec_version\": " << avcodec_version()
              << ",\n  \"playback_submission_target_met\": " << target;
    diag.fields();
    std::cout << "\n}\n";
    return completed ? 0 : 2;
}
int wmain(int argc, wchar_t** argv) {
    av_log_set_level(AV_LOG_QUIET); // scalar diagnostics only; no media paths.
    Diagnostics diag;
    std::string mode_name = "unknown";
    try {
        if (argc < 3 || argc > 6) {
            std::cerr << "Usage: pixelscope_video_probe.exe <file> <sw|hw|render|play> [seconds=60] [highres|legacy] [allow-vfr]\n";
            throw std::runtime_error("invalid arguments");
        }
        std::wstring mode = argv[2];
        require(mode == L"sw" || mode == L"hw" || mode == L"render" || mode == L"play", "invalid mode");
        mode_name.assign(mode.begin(), mode.end());
        int duration = 60;
        if (argc >= 4) {
            size_t end = 0;
            std::wstring arg = argv[3];
            duration = std::stoi(arg, &end);
            require(end == arg.size() && duration > 0 && duration <= 600, "seconds must be 1..600");
        }
        const std::wstring timer = argc >= 5 ? argv[4] : L"highres";
        require(timer == L"highres" || timer == L"legacy", "invalid timer mode");
        if (argc == 6) {
            require(std::wstring(argv[5]) == L"allow-vfr", "invalid VFR option");
            diag.allow_vfr = true;
        }
        return run(argv[1], mode, duration, timer == L"legacy", diag);
    } catch (const std::exception& error) {
        // std::stoi may throw a standard message; no input path is emitted.
        diag.reason(error.what());
        std::cerr << "probe failed: " << error.what() << '\n';
        std::cout << std::boolalpha << std::fixed << std::setprecision(4)
                  << "{\"mode\":";
        Diagnostics::string(mode_name);
        std::cout << ",\"completed\":false,\"width\":" << diag.width
                  << ",\"height\":" << diag.height << ",\"nominal_fps\":"
                  << (std::isfinite(diag.fps) ? diag.fps : 0);
        diag.fields();
        std::cout << "}\n";
        return 1;
    }
}
