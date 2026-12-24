#include "probe_core.hpp"
#include "pair_timing.hpp"
#include <array>

// Two input surfaces, one native-width GPU-side composition and one Present.
// No CPU texture readback, no shared cross-device handles, no app frame queue.
class PairRenderer {
    AVD3D11VADeviceContext* gpu_;
    ComPtr<ID3D11VideoDevice> video_;
    ComPtr<ID3D11VideoContext> vc_;
    ComPtr<IDXGISwapChain1> swap_;
    ComPtr<ID3D11VideoProcessorEnumerator> enumerator_;
    ComPtr<ID3D11VideoProcessor> processor_;
    ComPtr<ID3D11VideoProcessorOutputView> output_;
    UINT width_, height_;
    std::array<DXGI_FORMAT,2> formats_{DXGI_FORMAT_UNKNOWN, DXGI_FORMAT_UNKNOWN};
public:
    UINT vendor = 0, adapter = 0, output_width = 0, output_height = 0;
    UINT max_input_streams = 0, max_stream_states = 0;
    PairRenderer(AVD3D11VADeviceContext* gpu, HWND hwnd, UINT width, UINT height,
                 double fps, bool preview, UINT& reported_vendor, UINT& reported_adapter,
                 UINT& reported_streams, UINT& reported_states) : gpu_(gpu), width_(width), height_(height) {
        output_width = preview ? width : width * 2;
        output_height = preview ? height / 2 : height;
        require(output_height > 0, "invalid output dimensions");
        ContextLock lock(gpu);
        hr(gpu->device->QueryInterface(IID_PPV_ARGS(&video_)), "dual video device");
        hr(gpu->device_context->QueryInterface(IID_PPV_ARGS(&vc_)), "dual video context");
        ComPtr<IDXGIDevice> dxgi;
        hr(gpu->device->QueryInterface(IID_PPV_ARGS(&dxgi)), "dual DXGI device");
        ComPtr<IDXGIAdapter> a;
        hr(dxgi->GetAdapter(&a), "dual DXGI adapter");
        DXGI_ADAPTER_DESC info{};
        hr(a->GetDesc(&info), "dual adapter info");
        reported_vendor = vendor = info.VendorId; reported_adapter = adapter = info.DeviceId;
        ComPtr<IDXGIFactory2> factory;
        hr(a->GetParent(IID_PPV_ARGS(&factory)), "dual DXGI factory");
        D3D11_VIDEO_PROCESSOR_CONTENT_DESC content{};
        content.InputFrameFormat = D3D11_VIDEO_FRAME_FORMAT_PROGRESSIVE;
        content.InputWidth = width; content.InputHeight = height;
        content.OutputWidth = output_width; content.OutputHeight = output_height;
        content.InputFrameRate = content.OutputFrameRate = fps < 29.99 ? DXGI_RATIONAL{30000,1001} : DXGI_RATIONAL{30,1};
        content.Usage = D3D11_VIDEO_USAGE_PLAYBACK_NORMAL;
        hr(video_->CreateVideoProcessorEnumerator(&content, &enumerator_), "dual processor enumerator");
        D3D11_VIDEO_PROCESSOR_CAPS caps{};
        hr(enumerator_->GetVideoProcessorCaps(&caps), "dual processor caps");
        reported_streams = max_input_streams = caps.MaxInputStreams; reported_states = max_stream_states = caps.MaxStreamStates;
        require(max_input_streams >= 2 && max_stream_states >= 2, "GPU_VIDEO_PROCESSOR_TWO_STREAMS_UNSUPPORTED");
        UINT output_caps = 0;
        hr(enumerator_->CheckVideoProcessorFormat(DXGI_FORMAT_B8G8R8A8_UNORM, &output_caps), "dual output format check");
        require(output_caps & D3D11_VIDEO_PROCESSOR_FORMAT_SUPPORT_OUTPUT, "dual BGRA output unsupported");
        hr(video_->CreateVideoProcessor(enumerator_.Get(), 0, &processor_), "dual video processor");
        DXGI_SWAP_CHAIN_DESC1 desc{};
        desc.Width = output_width; desc.Height = output_height;
        desc.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
        desc.SampleDesc.Count = 1;
        desc.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;
        desc.BufferCount = 2;
        desc.SwapEffect = DXGI_SWAP_EFFECT_FLIP_SEQUENTIAL;
        desc.Scaling = DXGI_SCALING_STRETCH;
        desc.AlphaMode = DXGI_ALPHA_MODE_IGNORE;
        hr(factory->CreateSwapChainForHwnd(gpu->device, hwnd, &desc, nullptr, nullptr, &swap_), "dual swap chain");
        hr(factory->MakeWindowAssociation(hwnd, DXGI_MWA_NO_ALT_ENTER), "dual window association");
        ComPtr<ID3D11Texture2D> back;
        hr(swap_->GetBuffer(0, IID_PPV_ARGS(&back)), "dual back buffer");
        D3D11_VIDEO_PROCESSOR_OUTPUT_VIEW_DESC out{};
        out.ViewDimension = D3D11_VPOV_DIMENSION_TEXTURE2D;
        hr(video_->CreateVideoProcessorOutputView(back.Get(), enumerator_.Get(), &out, &output_), "dual output view");
        RECT src{0,0,static_cast<LONG>(width),static_cast<LONG>(height)};
        RECT target{0,0,static_cast<LONG>(output_width),static_cast<LONG>(output_height)};
        vc_->VideoProcessorSetOutputTargetRect(processor_.Get(), TRUE, &target);
        D3D11_VIDEO_PROCESSOR_COLOR_SPACE color{};
        color.RGB_Range = 0; color.Nominal_Range = D3D11_VIDEO_PROCESSOR_NOMINAL_RANGE_0_255;
        vc_->VideoProcessorSetOutputColorSpace(processor_.Get(), &color);
        for (UINT i=0;i<2;++i) {
            RECT dest{static_cast<LONG>(i*output_width/2),0,static_cast<LONG>((i+1)*output_width/2),static_cast<LONG>(output_height)};
            vc_->VideoProcessorSetStreamFrameFormat(processor_.Get(), i, D3D11_VIDEO_FRAME_FORMAT_PROGRESSIVE);
            vc_->VideoProcessorSetStreamSourceRect(processor_.Get(), i, TRUE, &src);
            vc_->VideoProcessorSetStreamDestRect(processor_.Get(), i, TRUE, &dest);
            vc_->VideoProcessorSetStreamAutoProcessingMode(processor_.Get(), i, FALSE);
        }
    }
    void draw(AVFrame* a, AVFrame* b, UINT ordinal) {
        ContextLock lock(gpu_);
        AVFrame* frames[]{a,b};
        std::array<ComPtr<ID3D11VideoProcessorInputView>,2> views;
        D3D11_VIDEO_PROCESSOR_STREAM streams[2]{};
        for (UINT i=0;i<2;++i) {
            auto* f=frames[i];
            require(f->width == static_cast<int>(width_) && f->height == static_cast<int>(height_), "pair dimensions changed");
            require(f->color_trc != AVCOL_TRC_SMPTE2084 && f->color_trc != AVCOL_TRC_ARIB_STD_B67, "pair HDR unsupported");
            require(f->colorspace == AVCOL_SPC_BT709 || f->colorspace == AVCOL_SPC_UNSPECIFIED, "pair SDR matrix unsupported");
            require(f->color_primaries == AVCOL_PRI_BT709 || f->color_primaries == AVCOL_PRI_UNSPECIFIED, "pair SDR primaries unsupported");
            require(!av_frame_get_side_data(f, AV_FRAME_DATA_DISPLAYMATRIX), "pair display matrix unsupported");
            auto* texture = reinterpret_cast<ID3D11Texture2D*>(f->data[0]);
            const auto slice = reinterpret_cast<uintptr_t>(f->data[1]);
            require(texture != nullptr, "pair missing decoder texture");
            ComPtr<ID3D11Device> owner;
            texture->GetDevice(&owner);
            require(owner.Get() == gpu_->device, "pair texture device mismatch");
            D3D11_TEXTURE2D_DESC tex{};
            texture->GetDesc(&tex);
            require(slice < tex.ArraySize, "pair invalid decoder slice");
            require(tex.Format == DXGI_FORMAT_NV12 || tex.Format == DXGI_FORMAT_P010, "pair unsupported surface format");
            if (formats_[i] == DXGI_FORMAT_UNKNOWN) {
                UINT flags=0;
                hr(enumerator_->CheckVideoProcessorFormat(tex.Format, &flags), "pair input format check");
                require(flags & D3D11_VIDEO_PROCESSOR_FORMAT_SUPPORT_INPUT, "pair processor input unsupported");
                formats_[i] = tex.Format;
            }
            require(formats_[i] == tex.Format, "pair surface format changed");
            D3D11_VIDEO_PROCESSOR_COLOR_SPACE color{};
            color.YCbCr_Matrix = 1;
            color.Nominal_Range = f->color_range == AVCOL_RANGE_JPEG
                ? D3D11_VIDEO_PROCESSOR_NOMINAL_RANGE_0_255 : D3D11_VIDEO_PROCESSOR_NOMINAL_RANGE_16_235;
            vc_->VideoProcessorSetStreamColorSpace(processor_.Get(), i, &color);
            D3D11_VIDEO_PROCESSOR_INPUT_VIEW_DESC view{};
            view.ViewDimension = D3D11_VPIV_DIMENSION_TEXTURE2D;
            view.Texture2D.ArraySlice = static_cast<UINT>(slice);
            hr(video_->CreateVideoProcessorInputView(texture, enumerator_.Get(), &view, &views[i]), "pair input view");
            streams[i].Enable = TRUE;
            streams[i].InputFrameOrField = ordinal;
            streams[i].pInputSurface = views[i].Get();
        }
        hr(vc_->VideoProcessorBlt(processor_.Get(), output_.Get(), ordinal, 2, streams), "pair processor blit");
    }
    void present(bool paced) {
        HRESULT result=swap_->Present(paced ? 1 : 0,0);
        require(result == S_OK || FAILED(result), "pair present not accepted");
        hr(result,"pair present");
    }
};

struct PairReport {
    Diagnostics a,b;
    std::string mode="unknown", stage="arguments";
    std::vector<std::string> reasons;
    bool completed=false, closed=false, pause_used=false, shared_device=false, preview=false, target=false;
    int requested=60;
    uint64_t decoded_a=0, decoded_b=0, pairs=0, presented=0, dropped=0, before=0, after=0, expected_pairs=0;
    UINT output_width=0, output_height=0, vendor=0, adapter=0, max_input_streams=0, max_stream_states=0;
    double active=0, wall=0, cpu=0, max_skew=0, decode_a_s=0, decode_b_s=0, blit_s=0, present_s=0, first_pair_ms=0;
    uint64_t rss_start=0, rss_max=0, rss_end=0;
    std::vector<double> gaps, decode_a_ms, decode_b_ms, present_ms, lateness;
    std::string timer="not_applicable";
    void emit() const {
        const double pair_fps=presented/std::max(active,1e-9);
        std::cout<<std::boolalpha<<std::fixed<<std::setprecision(4)
            <<"{\"schema\":1,\"mode\":"; Diagnostics::string(mode);
        std::cout<<",\"stage\":"; Diagnostics::string(stage);
        std::cout<<",\"completed\":"<<completed<<",\"closed\":"<<closed<<",\"pause_used\":"<<pause_used
            <<",\"shared_d3d11_device\":"<<shared_device<<",\"preview_output\":"<<preview
            <<",\"requested_media_s\":"<<requested<<",\"decoded_a\":"<<decoded_a<<",\"decoded_b\":"<<decoded_b
            <<",\"hw_d3d11_frames_a\":"<<(mode!="sw"&&shared_device?decoded_a:0)
            <<",\"hw_d3d11_frames_b\":"<<(mode!="sw"&&shared_device?decoded_b:0)
            <<",\"expected_pairs\":"<<expected_pairs<<",\"paired\":"<<pairs<<",\"present_accepted\":"<<presented<<",\"late_dropped_pairs\":"<<dropped
            <<",\"late_dropped_before_wait\":"<<before<<",\"late_dropped_after_wait\":"<<after
            <<",\"unsubmitted_pairs\":"<<((mode=="play"||mode=="render")?pairs-presented-dropped:0)
            <<",\"drop_ratio\":"<<static_cast<double>(dropped)/std::max<uint64_t>(pairs,1)
            <<",\"max_normalized_pts_skew_ms\":"<<max_skew*1000
            <<",\"wall_s\":"<<wall<<",\"active_s\":"<<active
            <<",\"accepted_present_fps\":"<<pair_fps<<",\"accepted_source_frames_per_s\":"<<2*pair_fps
            <<",\"pair_throughput_fps\":"<<pairs/std::max(active,1e-9)
            <<",\"decode_a_call_s\":"<<decode_a_s<<",\"decode_b_call_s\":"<<decode_b_s
            <<",\"decode_a_call_p95_ms\":"<<percentile95(decode_a_ms)<<",\"decode_b_call_p95_ms\":"<<percentile95(decode_b_ms)
            <<",\"present_call_p95_ms\":"<<percentile95(present_ms)<<",\"present_gap_p95_ms\":"<<percentile95(gaps)
            <<",\"present_return_lateness_p95_ms\":"<<percentile95(lateness)
            <<",\"blit_submit_s\":"<<blit_s<<",\"present_call_s\":"<<present_s<<",\"first_pair_ms\":"<<first_pair_ms
            <<",\"process_cpu_core_equivalents\":"<<cpu/std::max(wall,1e-9)
            <<",\"working_set_start_bytes\":"<<rss_start<<",\"working_set_sampled_max_bytes\":"<<rss_max
            <<",\"working_set_end_bytes\":"<<rss_end<<",\"cpu_readback_calls\":0"
            <<",\"output_width\":"<<output_width<<",\"output_height\":"<<output_height
            <<",\"adapter_vendor_id\":"<<vendor<<",\"adapter_device_id\":"<<adapter
            <<",\"max_input_streams\":"<<max_input_streams<<",\"max_stream_states\":"<<max_stream_states
            <<",\"dual_playback_submission_target_met\":"<<target<<",\"timer_kind\":";
        Diagnostics::string(timer);
        std::cout<<",\"rejected_reasons\":[";
        for(size_t i=0;i<reasons.size();++i){if(i)std::cout<<',';Diagnostics::string(reasons[i]);}
        auto input=[](const Diagnostics& d){
            std::cout<<"{\"width\":"<<d.width<<",\"height\":"<<d.height<<",\"nominal_fps\":"<<(std::isfinite(d.fps)?d.fps:0);
            d.fields(); std::cout<<'}';
        };
        std::cout<<"],\"input_a\":";input(a);std::cout<<",\"input_b\":";input(b);std::cout<<"}\n";
    }
};
static double frame_pts(AVFrame* f, Decoder& d, Diagnostics& info) {
    require(f->width == info.width && f->height == info.height, "PAIR_RESOLUTION_CHANGE");
    require(!(f->flags & AV_FRAME_FLAG_INTERLACED), "PAIR_INTERLACED");
    require(f->best_effort_timestamp != AV_NOPTS_VALUE, "PAIR_MISSING_PTS");
    const double pts=static_cast<double>(f->best_effort_timestamp)*av_q2d(d.stream()->time_base);
    info.observe(pts); return pts;
}
static void check_path(const wchar_t* p) {
    const DWORD attr=GetFileAttributesW(p);
    require(attr!=INVALID_FILE_ATTRIBUTES && !(attr&FILE_ATTRIBUTE_DIRECTORY), "PAIR_INPUT_NOT_FILE");
}
static void run_pair(const wchar_t* path_a, const wchar_t* path_b, bool legacy, PairReport& r) {
    const bool paced=r.mode=="play", render=paced||r.mode=="render", hw=r.mode!="sw";
    r.stage="input_validation"; check_path(path_a); check_path(path_b);
    const auto opening=Clock::now();
    r.stage="open_a";
    Decoder a(utf8(path_a),hw,render,r.requested,r.a);
    r.stage="open_b";
    Decoder b(utf8(path_b),hw,render,r.requested,r.b,hw?a.device_ref():nullptr);
    if(hw) {
        r.shared_device=a.gpu()==b.gpu();
        require(r.shared_device,"PAIR_D3D11_DEVICE_MISMATCH");
    }
    r.stage="pair_contract";
    require(r.a.width==r.b.width && r.a.height==r.b.height,"PAIR_DIMENSIONS_MISMATCH");
    probe::PairTimeline timeline(r.a.fps,r.b.fps);
    r.expected_pairs=static_cast<uint64_t>(std::ceil(r.requested*r.a.fps-0.01));
    std::unique_ptr<Window> window;
    std::unique_ptr<PairRenderer> renderer;
    std::unique_ptr<probe::DeadlineWait> waiter;
    if(paced){waiter=std::make_unique<probe::DeadlineWait>(legacy);r.timer=waiter->kind();}
    if(render){
        r.stage="renderer_setup";
        r.output_width=static_cast<UINT>(r.a.width)*(r.preview?1:2);
        r.output_height=static_cast<UINT>(r.a.height)/(r.preview?2:1);
        int win_width=std::min(1280,r.a.width*2);
        int win_height=std::max(1,win_width*r.a.height/(r.a.width*2));
        window=std::make_unique<Window>(win_width,win_height,L"PixelScope Dual Probe | A left / B right | Space / Esc");
        renderer=std::make_unique<PairRenderer>(a.gpu(),window->handle,r.a.width,r.a.height,r.a.fps,r.preview,r.vendor,r.adapter,r.max_input_streams,r.max_stream_states);
        r.vendor=renderer->vendor;r.adapter=renderer->adapter;
        r.max_input_streams=renderer->max_input_streams;r.max_stream_states=renderer->max_stream_states;
    }
    const double cpu_start=cpu_seconds();
    r.rss_start=r.rss_max=working_set();
    const auto start=Clock::now();
    auto epoch=start,last_present=start;
    double paused_s=0;
    auto pump=[&](){
        if(!window)return;
        window->pump();
        if(window->paused&&!window->closed){
            r.pause_used=true;auto began=Clock::now();
            while(window->paused&&!window->closed){Sleep(5);window->pump();}
            auto delay=Clock::now()-began;epoch+=delay;paused_s+=std::chrono::duration<double>(delay).count();
        }
        r.closed=window->closed;
    };
    auto wait_until=[&](double target){
        for(;;){pump();double remaining=target-seconds(epoch);if(r.closed||remaining<=0)break;waiter->wait(remaining);}
    };
    auto update_metrics=[&](){
        r.wall=seconds(start);r.active=paced?seconds(epoch):r.wall-paused_s;
        r.cpu=cpu_seconds()-cpu_start;r.rss_end=working_set();r.rss_max=std::max(r.rss_max,r.rss_end);
        r.max_skew=timeline.max_skew();
    };
    try {
        while(!timeline.covered(r.requested)){
            pump();if(r.closed)break;
            r.stage="decode_a";auto t=Clock::now();auto* fa=a.next();double elapsed=seconds(t);
            r.decode_a_s+=elapsed;if(!fa){r.reasons.push_back("EARLY_EOF_A");break;}
            ++r.decoded_a;r.decode_a_ms.push_back(elapsed*1000);
            double pa=frame_pts(fa,a,r.a);
            r.stage="decode_b";t=Clock::now();auto* fb=b.next();elapsed=seconds(t);
            r.decode_b_s+=elapsed;if(!fb){r.reasons.push_back("EARLY_EOF_B");break;}
            ++r.decoded_b;r.decode_b_ms.push_back(elapsed*1000);
            double pb=frame_pts(fb,b,r.b);
            r.stage="pair_timing";const double target=timeline.accept(pa,pb);++r.pairs;
            if(r.pairs==1){r.first_pair_ms=seconds(opening)*1000;epoch=Clock::now();}
            const double before=seconds(epoch);
            if(paced)wait_until(target);else pump();
            if(r.closed)break;
            auto drop=paced?timeline.classify_drop(before,seconds(epoch),target):probe::DropStage::none;
            if(drop!=probe::DropStage::none){
                ++r.dropped;if(drop==probe::DropStage::before_wait)++r.before;else ++r.after;
            }else if(render){
                r.stage="pair_blit";t=Clock::now();renderer->draw(fa,fb,static_cast<UINT>(r.pairs-1));r.blit_s+=seconds(t);
                r.stage="pair_present";t=Clock::now();renderer->present(paced);const auto now=Clock::now();
                elapsed=seconds(t,now);r.present_s+=elapsed;r.present_ms.push_back(elapsed*1000);
                if(r.presented)r.gaps.push_back(seconds(last_present,now)*1000);
                if(paced)r.lateness.push_back(std::max(0.0,seconds(epoch,now)-target)*1000);
                last_present=now;++r.presented;
            }
            if(r.pairs%30==0)r.rss_max=std::max(r.rss_max,working_set());
        }
        if(paced&&timeline.covered(r.requested)&&!r.closed)wait_until(r.requested);
        if(hw){r.stage="gpu_drain";drain_gpu(a.gpu());}
        update_metrics();
        r.completed=timeline.covered(r.requested)&&!r.closed&&r.reasons.empty()&&r.decoded_a==r.pairs&&r.decoded_b==r.pairs;
        if(r.closed)r.reasons.push_back("WINDOW_CLOSED");
        const double fps=r.presented/std::max(r.active,1e-9);
        r.target=paced&&r.completed&&!r.pause_used&&!r.preview&&r.shared_device&&r.a.width==3840&&r.a.height==2160&&
                 r.requested>=60&&r.active>=r.requested&&r.presented+r.dropped==r.pairs&&
                 r.pairs==r.expected_pairs&&
                 std::abs(fps-r.a.fps)<=r.a.fps*0.005&&static_cast<double>(r.dropped)/std::max<uint64_t>(r.pairs,1)<=0.001;
        r.stage=r.completed?"complete":"incomplete";
    }catch(...){
        // Preserve progress without masking the original error; decoder/renderer RAII releases resources.
        try{update_metrics();}catch(...){}
        throw;
    }
}
int wmain(int argc,wchar_t** argv){
    av_log_set_level(AV_LOG_QUIET);
    PairReport r;
    try{
        require(argc>=4&&argc<=7,"usage: dual.exe A B sw/hw/render/play [seconds] [highres/legacy] [native/preview]");
        const std::wstring mode=argv[3];
        require(mode==L"sw"||mode==L"hw"||mode==L"render"||mode==L"play","invalid pair mode");
        r.mode=mode==L"sw"?"sw":mode==L"hw"?"hw":mode==L"render"?"render":"play";
        if(argc>=5){size_t end=0;std::wstring s=argv[4];r.requested=std::stoi(s,&end);require(end==s.size()&&r.requested>0&&r.requested<=600,"invalid seconds");}
        const std::wstring timer=argc>=6?argv[5]:L"highres";require(timer==L"highres"||timer==L"legacy","invalid timer");
        const std::wstring output=argc==7?argv[6]:L"native";require(output==L"native"||output==L"preview","invalid output");
        r.preview=output==L"preview";
        run_pair(argv[1],argv[2],timer==L"legacy",r);
    }catch(const std::exception& e){r.reasons.push_back(e.what());std::cerr<<"probe failed: "<<e.what()<<'\n';r.emit();return 1;}
    r.emit();return r.completed?0:2;
}
