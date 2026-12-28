#include "probe_core.hpp"
#include "nstream_timing.hpp"
#include <array>
#include <vector>
#include <d3d11_4.h>
#include <thread>
#include <exception>
#include "bounded_queue.hpp"

// One to four input surfaces, one native-width GPU-side composition and one Present.
// No CPU texture readback, no shared cross-device handles, no app frame queue.
class NRenderer {
    AVD3D11VADeviceContext* gpu_;
    ComPtr<ID3D11VideoDevice> video_;
    ComPtr<ID3D11VideoContext> vc_;
    ComPtr<IDXGISwapChain1> swap_;
    ComPtr<ID3D11VideoProcessorEnumerator> enumerator_;
    ComPtr<ID3D11VideoProcessor> processor_;
    ComPtr<ID3D11VideoProcessorOutputView> output_;
    UINT width_, height_, count_;
    std::array<DXGI_FORMAT,4> formats_{};
public:
    UINT vendor = 0, adapter = 0, output_width = 0, output_height = 0;
    UINT max_input_streams = 0, max_stream_states = 0;
    NRenderer(AVD3D11VADeviceContext* gpu, HWND hwnd, UINT width, UINT height,
                 double fps, unsigned count, bool preview, UINT& reported_vendor, UINT& reported_adapter,
                 UINT& reported_streams, UINT& reported_states) : gpu_(gpu), width_(width), height_(height), count_(count) {
        const auto grid=probe::grid(count,width,height,preview);
        output_width=grid.width; output_height=grid.height;
        require(output_height > 0, "invalid output dimensions");
        ContextLock lock(gpu);
        hr(gpu->device->QueryInterface(IID_PPV_ARGS(&video_)), "nstream video device");
        hr(gpu->device_context->QueryInterface(IID_PPV_ARGS(&vc_)), "nstream video context");
        ComPtr<IDXGIDevice> dxgi;
        hr(gpu->device->QueryInterface(IID_PPV_ARGS(&dxgi)), "nstream DXGI device");
        ComPtr<IDXGIAdapter> a;
        hr(dxgi->GetAdapter(&a), "nstream DXGI adapter");
        DXGI_ADAPTER_DESC info{};
        hr(a->GetDesc(&info), "nstream adapter info");
        reported_vendor = vendor = info.VendorId; reported_adapter = adapter = info.DeviceId;
        ComPtr<IDXGIFactory2> factory;
        hr(a->GetParent(IID_PPV_ARGS(&factory)), "nstream DXGI factory");
        D3D11_VIDEO_PROCESSOR_CONTENT_DESC content{};
        content.InputFrameFormat = D3D11_VIDEO_FRAME_FORMAT_PROGRESSIVE;
        content.InputWidth = width; content.InputHeight = height;
        content.OutputWidth = output_width; content.OutputHeight = output_height;
        content.InputFrameRate = content.OutputFrameRate = fps < 29.99 ? DXGI_RATIONAL{30000,1001} : DXGI_RATIONAL{30,1};
        content.Usage = D3D11_VIDEO_USAGE_PLAYBACK_NORMAL;
        hr(video_->CreateVideoProcessorEnumerator(&content, &enumerator_), "nstream processor enumerator");
        D3D11_VIDEO_PROCESSOR_CAPS caps{};
        hr(enumerator_->GetVideoProcessorCaps(&caps), "nstream processor caps");
        reported_streams = max_input_streams = caps.MaxInputStreams; reported_states = max_stream_states = caps.MaxStreamStates;
        require(max_input_streams >= count && max_stream_states >= count, "GPU_VIDEO_PROCESSOR_N_STREAMS_UNSUPPORTED");
        UINT output_caps = 0;
        hr(enumerator_->CheckVideoProcessorFormat(DXGI_FORMAT_B8G8R8A8_UNORM, &output_caps), "nstream output format check");
        require(output_caps & D3D11_VIDEO_PROCESSOR_FORMAT_SUPPORT_OUTPUT, "nstream BGRA output unsupported");
        hr(video_->CreateVideoProcessor(enumerator_.Get(), 0, &processor_), "nstream video processor");
        DXGI_SWAP_CHAIN_DESC1 desc{};
        desc.Width = output_width; desc.Height = output_height;
        desc.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
        desc.SampleDesc.Count = 1;
        desc.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;
        desc.BufferCount = 2;
        desc.SwapEffect = DXGI_SWAP_EFFECT_FLIP_SEQUENTIAL;
        desc.Scaling = DXGI_SCALING_STRETCH;
        desc.AlphaMode = DXGI_ALPHA_MODE_IGNORE;
        hr(factory->CreateSwapChainForHwnd(gpu->device, hwnd, &desc, nullptr, nullptr, &swap_), "nstream swap chain");
        hr(factory->MakeWindowAssociation(hwnd, DXGI_MWA_NO_ALT_ENTER), "nstream window association");
        ComPtr<ID3D11Texture2D> back;
        hr(swap_->GetBuffer(0, IID_PPV_ARGS(&back)), "nstream back buffer");
        D3D11_VIDEO_PROCESSOR_OUTPUT_VIEW_DESC out{};
        out.ViewDimension = D3D11_VPOV_DIMENSION_TEXTURE2D;
        hr(video_->CreateVideoProcessorOutputView(back.Get(), enumerator_.Get(), &out, &output_), "nstream output view");
        RECT src{0,0,static_cast<LONG>(width),static_cast<LONG>(height)};
        RECT target{0,0,static_cast<LONG>(output_width),static_cast<LONG>(output_height)};
        vc_->VideoProcessorSetOutputTargetRect(processor_.Get(), TRUE, &target);
        D3D11_VIDEO_PROCESSOR_COLOR_SPACE color{};
        color.RGB_Range = 0; color.Nominal_Range = D3D11_VIDEO_PROCESSOR_NOMINAL_RANGE_0_255;
        vc_->VideoProcessorSetOutputColorSpace(processor_.Get(), &color);
        D3D11_VIDEO_COLOR black{};black.RGBA.A=1.0f;
        vc_->VideoProcessorSetOutputBackgroundColor(processor_.Get(), FALSE, &black);
        for (UINT i=0;i<count_;++i) {
            const UINT x=i%grid.columns,y=i/grid.columns;
            RECT dest{static_cast<LONG>(x*output_width/grid.columns),static_cast<LONG>(y*output_height/grid.rows),static_cast<LONG>((x+1)*output_width/grid.columns),static_cast<LONG>((y+1)*output_height/grid.rows)};
            vc_->VideoProcessorSetStreamFrameFormat(processor_.Get(), i, D3D11_VIDEO_FRAME_FORMAT_PROGRESSIVE);
            vc_->VideoProcessorSetStreamSourceRect(processor_.Get(), i, TRUE, &src);
            vc_->VideoProcessorSetStreamDestRect(processor_.Get(), i, TRUE, &dest);
            vc_->VideoProcessorSetStreamAutoProcessingMode(processor_.Get(), i, FALSE);
        }
    }
    void draw(const std::vector<AVFrame*>& frames, UINT ordinal) {
        ContextLock lock(gpu_);
        require(frames.size()==count_, "NSTREAM_FRAME_COUNT");
        std::array<ComPtr<ID3D11VideoProcessorInputView>,4> views;
        D3D11_VIDEO_PROCESSOR_STREAM streams[4]{};
        for (UINT i=0;i<count_;++i) {
            auto* f=frames[i];
            require(f->width == static_cast<int>(width_) && f->height == static_cast<int>(height_), "nstream dimensions changed");
            require(f->color_trc != AVCOL_TRC_SMPTE2084 && f->color_trc != AVCOL_TRC_ARIB_STD_B67, "nstream HDR unsupported");
            require(f->colorspace == AVCOL_SPC_BT709 || f->colorspace == AVCOL_SPC_UNSPECIFIED, "nstream SDR matrix unsupported");
            require(f->color_primaries == AVCOL_PRI_BT709 || f->color_primaries == AVCOL_PRI_UNSPECIFIED, "nstream SDR primaries unsupported");
            require(!av_frame_get_side_data(f, AV_FRAME_DATA_DISPLAYMATRIX), "nstream display matrix unsupported");
            auto* texture = reinterpret_cast<ID3D11Texture2D*>(f->data[0]);
            const auto slice = reinterpret_cast<uintptr_t>(f->data[1]);
            require(texture != nullptr, "nstream missing decoder texture");
            ComPtr<ID3D11Device> owner;
            texture->GetDevice(&owner);
            require(owner.Get() == gpu_->device, "nstream texture device mismatch");
            D3D11_TEXTURE2D_DESC tex{};
            texture->GetDesc(&tex);
            require(slice < tex.ArraySize, "nstream invalid decoder slice");
            require(tex.Format == DXGI_FORMAT_NV12 || tex.Format == DXGI_FORMAT_P010, "nstream unsupported surface format");
            if (formats_[i] == DXGI_FORMAT_UNKNOWN) {
                UINT flags=0;
                hr(enumerator_->CheckVideoProcessorFormat(tex.Format, &flags), "nstream input format check");
                require(flags & D3D11_VIDEO_PROCESSOR_FORMAT_SUPPORT_INPUT, "nstream processor input unsupported");
                formats_[i] = tex.Format;
            }
            require(formats_[i] == tex.Format, "nstream surface format changed");
            D3D11_VIDEO_PROCESSOR_COLOR_SPACE color{};
            color.YCbCr_Matrix = 1;
            color.Nominal_Range = f->color_range == AVCOL_RANGE_JPEG
                ? D3D11_VIDEO_PROCESSOR_NOMINAL_RANGE_0_255 : D3D11_VIDEO_PROCESSOR_NOMINAL_RANGE_16_235;
            vc_->VideoProcessorSetStreamColorSpace(processor_.Get(), i, &color);
            D3D11_VIDEO_PROCESSOR_INPUT_VIEW_DESC view{};
            view.ViewDimension = D3D11_VPIV_DIMENSION_TEXTURE2D;
            view.Texture2D.ArraySlice = static_cast<UINT>(slice);
            hr(video_->CreateVideoProcessorInputView(texture, enumerator_.Get(), &view, &views[i]), "nstream input view");
            streams[i].Enable = TRUE;
            streams[i].InputFrameOrField = ordinal;
            streams[i].pInputSurface = views[i].Get();
        }
        hr(vc_->VideoProcessorBlt(processor_.Get(), output_.Get(), ordinal, count_, streams), "nstream processor blit");
    }
    void present(bool paced) {
        HRESULT result=swap_->Present(paced ? 1 : 0,0);
        require(result == S_OK || FAILED(result), "nstream present not accepted");
        hr(result,"nstream present");
    }
};

struct Samples {
    std::vector<double> ms;
    void add(double elapsed){ms.push_back(elapsed*1000);}
    void emit() const {
        auto sorted=ms;std::sort(sorted.begin(),sorted.end());
        auto p=[&](double q){return sorted.empty()?0.0:sorted[static_cast<size_t>(std::ceil(q*sorted.size()))-1];};
        std::cout<<"{\"count\":"<<ms.size()<<",\"p50_ms\":"<<p(.5)<<",\"p95_ms\":"<<p(.95)
                 <<",\"p99_ms\":"<<p(.99)<<",\"max_ms\":"<<p(1)<<'}';
    }
};
struct Input {
    Diagnostics info;
    uint64_t decoded=0;
    Samples decode;
};
struct Report {
    std::vector<Input> inputs;
    std::vector<std::string> reasons, gate_reasons;
    std::string mode="unknown", stage="arguments",timer="not_applicable";
    bool completed=false,closed=false,paused=false,shared=false,preview=false;
    int requested=60, active_input=-1, queue_depth=0;
    bool multithread_protected=false;
    uint64_t produced=0, queue_peak=0, producer_full_waits=0, consumer_empty_waits=0;
    double prefill_ms=0;
    Samples producer_wait, consumer_wait;
    uint64_t sets=0,expected=0,presented=0,dropped=0,before=0,after=0;
    UINT width=0,height=0,vendor=0,adapter=0,max_streams=0,max_states=0;
    double active=0,wall=0,cpu=0,skew=0,first_ms=0;
    uint64_t rss_start=0,rss_max=0,rss_end=0;
    Samples decode_set,blit,present,gaps,lateness,wait;
    void emit() const {
        const bool render=mode=="render"||mode=="play", paced=mode=="play";
        const double fps=presented/std::max(active,1e-9);
        auto strings=[](const std::vector<std::string>& values){std::cout<<'[';for(size_t i=0;i<values.size();++i){if(i)std::cout<<',';Diagnostics::string(values[i]);}std::cout<<']';};
        std::cout<<std::boolalpha<<std::fixed<<std::setprecision(4)<<"{\"schema\":1,\"mode\":";Diagnostics::string(mode);
        std::cout<<",\"stage\":";Diagnostics::string(stage);
        std::cout<<",\"timer_kind\":";Diagnostics::string(timer);
        std::cout<<",\"stream_count\":"<<inputs.size()<<",\"active_input_index\":"<<active_input
            <<",\"queue_depth\":"<<queue_depth<<",\"queue_peak_sets\":"<<queue_peak
            <<",\"produced_sets\":"<<produced<<",\"producer_full_waits\":"<<producer_full_waits
            <<",\"consumer_empty_waits\":"<<consumer_empty_waits<<",\"prefill_ms\":"<<prefill_ms
            <<",\"d3d11_multithread_protected\":"<<multithread_protected
            <<",\"completed\":"<<completed<<",\"closed\":"<<closed<<",\"pause_used\":"<<paused
            <<",\"shared_d3d11_device\":"<<shared<<",\"preview_output\":"<<preview<<",\"requested_media_s\":"<<requested
            <<",\"expected_sets\":"<<expected<<",\"matched_sets\":"<<sets<<",\"present_accepted\":"<<presented
            <<",\"late_dropped_sets\":"<<dropped<<",\"late_dropped_before_wait\":"<<before<<",\"late_dropped_after_wait\":"<<after
            <<",\"unsubmitted_sets\":"<<(render?sets-presented-dropped:0)
            <<",\"drop_ratio\":"<<double(dropped)/std::max<uint64_t>(sets,1)
            <<",\"max_normalized_pts_skew_ms\":"<<1000*skew<<",\"wall_s\":"<<wall<<",\"active_s\":"<<active
            <<",\"accepted_present_fps\":"<<fps<<",\"accepted_source_frames_per_s\":"<<fps*inputs.size()
            <<",\"set_throughput_fps\":"<<sets/std::max(active,1e-9)<<",\"first_set_ms\":"<<first_ms
            <<",\"process_cpu_core_equivalents\":"<<cpu/std::max(wall,1e-9)
            <<",\"working_set_start_bytes\":"<<rss_start<<",\"working_set_sampled_max_bytes\":"<<rss_max<<",\"working_set_end_bytes\":"<<rss_end
            <<",\"cpu_readback_calls\":0,\"output_width\":"<<width<<",\"output_height\":"<<height
            <<",\"adapter_vendor_id\":"<<vendor<<",\"adapter_device_id\":"<<adapter<<",\"max_input_streams\":"<<max_streams<<",\"max_stream_states\":"<<max_states
            <<",\"present_applicable\":"<<render<<",\"playback_target_applicable\":"<<(paced&&!preview)
            <<",\"nstream_playback_submission_target_met\":"<<(paced&&!preview&&completed&&gate_reasons.empty())
            <<",\"target_failure_reasons\":";strings(gate_reasons);
        std::cout<<",\"rejected_reasons\":";strings(reasons);
        std::cout<<",\"decode_set_timing\":";decode_set.emit();
        std::cout<<",\"blit_submit_timing\":";blit.emit();
        std::cout<<",\"present_call_timing\":";present.emit();
        std::cout<<",\"present_gap_timing\":";gaps.emit();
        std::cout<<",\"present_return_lateness\":";lateness.emit();
        std::cout<<",\"wait_timing\":";wait.emit();
        std::cout<<",\"producer_queue_wait_timing\":";producer_wait.emit();
        std::cout<<",\"consumer_queue_wait_timing\":";consumer_wait.emit();
        std::cout<<",\"inputs\":[";
        for(size_t i=0;i<inputs.size();++i){
            if(i)std::cout<<',';const auto& v=inputs[i];const auto& d=v.info;
            std::cout<<"{\"index\":"<<i<<",\"decoded\":"<<v.decoded<<",\"hw_d3d11_frames\":"<<(mode!="sw"?v.decoded:0)
                <<",\"width\":"<<d.width<<",\"height\":"<<d.height<<",\"nominal_fps\":"<<(std::isfinite(d.fps)?d.fps:0);
            d.fields();std::cout<<",\"decode_call_timing\":";v.decode.emit();std::cout<<'}';
        }
        std::cout<<"]}\n";
    }
    void evaluate(){
        if(mode!="play"||preview)return;
        if(!completed)gate_reasons.push_back("INCOMPLETE");
        if(paused)gate_reasons.push_back("PAUSE_USED");
        if(!shared)gate_reasons.push_back("DEVICE_NOT_SHARED");
        if(inputs.empty()||inputs.front().info.width!=3840||inputs.front().info.height!=2160)gate_reasons.push_back("NOT_4K");
        if(requested<60||active<requested)gate_reasons.push_back("INSUFFICIENT_DURATION");
        if(sets!=expected||presented+dropped!=sets)gate_reasons.push_back("SET_ACCOUNTING");
        if(!inputs.empty()&&std::abs(presented/std::max(active,1e-9)-inputs.front().info.fps)>inputs.front().info.fps*.005)gate_reasons.push_back("PRESENT_FPS");
        if(double(dropped)/std::max<uint64_t>(sets,1)>.001)gate_reasons.push_back("DROP_RATIO");
    }
};
static void run(const std::vector<const wchar_t*>& paths,bool legacy,Report& r){
    const bool paced=r.mode=="play",render=paced||r.mode=="render",hw=r.mode!="sw";
    r.inputs.resize(paths.size());
    const auto opening=Clock::now();
    std::vector<std::unique_ptr<Decoder>> decoders;
    std::vector<double> rates;
    r.stage="open_input";
    for(size_t i=0;i<paths.size();++i){
        r.active_input=static_cast<int>(i);
        const auto attr=GetFileAttributesW(paths[i]);
        require(attr!=INVALID_FILE_ATTRIBUTES&&!(attr&FILE_ATTRIBUTE_DIRECTORY),"NSTREAM_INPUT_NOT_FILE");
        decoders.push_back(std::make_unique<Decoder>(utf8(paths[i]),hw,render,r.requested,r.inputs[i].info,
            hw&&i?decoders.front()->device_ref():nullptr, r.queue_depth ? r.queue_depth+2 : 0));
        rates.push_back(r.inputs[i].info.fps);
    }
    r.active_input=-1;r.stage="stream_contract";
    const auto& first=r.inputs.front().info;
    for(const auto& v:r.inputs)require(v.info.width==first.width&&v.info.height==first.height,"NSTREAM_DIMENSIONS_MISMATCH");
    if(hw){
        r.shared=std::all_of(decoders.begin(),decoders.end(),[&](const auto& d){return d->gpu()==decoders.front()->gpu();});
        require(r.shared,"NSTREAM_DEVICE_MISMATCH");
        if(r.queue_depth){
            // FFmpeg's lock protects compound decode/VP operations. D3D11's
            // internal protection additionally covers DXGI/Present interactions.
            ComPtr<ID3D11Multithread> mt;
            hr(decoders.front()->gpu()->device_context->QueryInterface(IID_PPV_ARGS(&mt)), "D3D11 multithread interface");
            mt->SetMultithreadProtected(TRUE);
            r.multithread_protected=mt->GetMultithreadProtected()!=FALSE;
            require(r.multithread_protected,"D3D11_MULTITHREAD_PROTECTION_FAILED");
        }
    }
    probe::NStreamTimeline timeline(rates);
    r.expected=static_cast<uint64_t>(std::ceil(r.requested*first.fps-.01));
    std::unique_ptr<Window> window;
    std::unique_ptr<NRenderer> renderer;
    std::unique_ptr<probe::DeadlineWait> waiter;
    if(paced){waiter=std::make_unique<probe::DeadlineWait>(legacy);r.timer=waiter->kind();}
    if(render){
        r.stage="renderer_setup";
        const auto grid=probe::grid(static_cast<unsigned>(paths.size()),first.width,first.height,r.preview);
        r.width=grid.width;r.height=grid.height;
        const int w=static_cast<int>(std::min(1280u,r.width));
        window=std::make_unique<Window>(w,std::max(1,static_cast<int>(w*r.height/r.width)),L"PixelScope N-stream | Space / Esc");
        renderer=std::make_unique<NRenderer>(decoders.front()->gpu(),window->handle,first.width,first.height,first.fps,
            static_cast<unsigned>(paths.size()),r.preview,r.vendor,r.adapter,r.max_streams,r.max_states);
    }
    const auto start=Clock::now();auto epoch=start,last_present=start;
    const double cpu_start=cpu_seconds();double paused_s=0;
    r.rss_start=r.rss_max=working_set();
    auto pump=[&](){
        if(!window)return;
        window->pump();
        if(window->paused&&!window->closed){
            r.paused=true;const auto began=Clock::now();
            while(window->paused&&!window->closed){Sleep(5);window->pump();}
            const auto delay=Clock::now()-began;epoch+=delay;paused_s+=std::chrono::duration<double>(delay).count();
        }
        r.closed=window->closed;
    };
    auto wait_until=[&](double target){for(;;){pump();const double remaining=target-seconds(epoch);if(r.closed||remaining<=0)break;waiter->wait(remaining);}};
    auto update=[&](){r.wall=seconds(start);r.active=paced?seconds(epoch):r.wall-paused_s;r.cpu=cpu_seconds()-cpu_start;
        r.rss_end=working_set();r.rss_max=std::max(r.rss_max,r.rss_end);r.skew=timeline.max_skew();};
    std::vector<AVFrame*> frames(paths.size());std::vector<double> pts(paths.size());
    // Only producer touches decoder scratch frames, input observations and the
    // matching timeline. Consumer owns window, report playback metrics and VP.
    auto decode=[&](std::string& stage,int& active_input,std::vector<AVFrame*>& scratch){
            const auto set_start=Clock::now();
            for(size_t i=0;i<paths.size();++i){
                stage="decode";active_input=static_cast<int>(i);
                const auto t=Clock::now();auto* f=decoders[i]->next();r.inputs[i].decode.add(seconds(t));
                require(f!=nullptr,"NSTREAM_EARLY_EOF");++r.inputs[i].decoded;
                auto& info=r.inputs[i].info;
                require(f->width==info.width&&f->height==info.height,"NSTREAM_RESOLUTION_CHANGE");
                require(!(f->flags&AV_FRAME_FLAG_INTERLACED),"NSTREAM_INTERLACED");
                require(f->best_effort_timestamp!=AV_NOPTS_VALUE,"NSTREAM_MISSING_PTS");
                pts[i]=static_cast<double>(f->best_effort_timestamp)*av_q2d(decoders[i]->stream()->time_base);
                info.observe(pts[i]);scratch[i]=f;
            }
            r.decode_set.add(seconds(set_start));active_input=-1;stage="timeline";
            return timeline.accept(pts);
    };
    probe::Timeline pacing(first.fps);
    auto submit=[&](double target){
            
            const double before=seconds(epoch);
            const auto wt=Clock::now();if(paced)wait_until(target);else pump();if(paced)r.wait.add(seconds(wt));
            if(r.closed)return;
            const auto drop=paced?pacing.classify_drop(before,seconds(epoch),target):probe::DropStage::none;
            if(drop!=probe::DropStage::none){++r.dropped;if(drop==probe::DropStage::before_wait)++r.before;else ++r.after;}
            else if(render){
                r.stage="blit";auto t=Clock::now();renderer->draw(frames,static_cast<UINT>(r.sets-1));r.blit.add(seconds(t));
                r.stage="present";t=Clock::now();renderer->present(paced);const auto now=Clock::now();
                r.present.add(seconds(t,now));if(r.presented)r.gaps.add(seconds(last_present,now));
                if(paced)r.lateness.add(std::max(0.0,seconds(epoch,now)-target));
                last_present=now;++r.presented;
            }
        if(r.sets%30==0)r.rss_max=std::max(r.rss_max,working_set());
    };
    try{
        if(!r.queue_depth){
            while(!timeline.covered(r.requested)){
                pump();if(r.closed)break;
                const double target=decode(r.stage,r.active_input,frames);
                ++r.sets;++r.produced;
                if(r.sets==1){r.first_ms=seconds(opening)*1000;epoch=Clock::now();}
                submit(target);
                if(r.closed)break;
            }
        }else{
            struct FrameSet {
                double pts=0;
                std::vector<std::unique_ptr<AVFrame,FrameDelete>> frames;
            };
            probe::BoundedQueue<FrameSet> queue(static_cast<size_t>(r.queue_depth));
            using Pop=probe::BoundedQueue<FrameSet>::Pop;
            std::string producer_stage="decode";
            int producer_input=-1;
            std::exception_ptr producer_error;
            // Separate producer scratch: the consumer never reads decoder->next()
            // pointers; cloned AVFrames hold AVBufferRefs, not copied GPU pixels.
            std::vector<AVFrame*> producer_frames(paths.size());
            std::thread producer([&]{
                try{
                    while(!timeline.covered(r.requested)){
                        bool blocked=false;
                        const auto space_start=Clock::now();
                        if(!queue.wait_space(blocked))break;
                        if(blocked){++r.producer_full_waits;r.producer_wait.add(seconds(space_start));}
                        // decode() writes producer_frames via the scratch argument.
                        const double target=decode(producer_stage,producer_input,producer_frames);
                        FrameSet set;set.pts=target;set.frames.reserve(paths.size());
                        producer_stage="retain_frames";
                        for(auto* frame:producer_frames){
                            auto* copy=av_frame_clone(frame);
                            require(copy!=nullptr,"NSTREAM_FRAME_REF_FAILED");
                            set.frames.emplace_back(copy);
                        }
                        if(!queue.push(std::move(set)))break;
                        ++r.produced;
                    }
                }catch(...){producer_error=std::current_exception();}
                queue.finish();
            });
            auto stop=[&](bool cancel){
                if(cancel)queue.cancel();
                if(producer.joinable())producer.join();
                r.queue_peak=queue.peak();
            };
            try{
                r.stage="prefill";
                const auto prefill_start=Clock::now();
                while(!queue.prefilled_for(std::chrono::milliseconds(2))){pump();if(r.closed)break;}
                r.prefill_ms=seconds(prefill_start)*1000;
                if(!r.closed){
                    while(true){
                        pump();if(r.closed)break;
                        FrameSet set;
                        r.stage="queue_pop";
                        const auto pop_start=Clock::now();
                        const bool empty=queue.empty();
                        Pop state;
                        do{
                            state=queue.pop_for(set,std::chrono::milliseconds(2));
                            if(state==Pop::timeout){pump();if(r.closed)break;}
                        }while(state==Pop::timeout);
                        if(r.closed)break;
                        if(state==Pop::end)break;
                        if(empty){++r.consumer_empty_waits;r.consumer_wait.add(seconds(pop_start));}
                        ++r.sets;
                        if(r.sets==1){r.first_ms=seconds(opening)*1000;epoch=Clock::now();}
                        for(size_t i=0;i<set.frames.size();++i)frames[i]=set.frames[i].get();
                        submit(set.pts);
                        if(r.closed)break;
                    }
                }
                stop(r.closed);
                if(producer_error&&!r.closed){
                    r.stage=producer_stage;r.active_input=producer_input;
                    std::rethrow_exception(producer_error);
                }
            }catch(...){stop(true);throw;}
        }
        if(paced&&timeline.covered(r.requested)&&!r.closed)wait_until(r.requested);
        if(hw){r.stage="gpu_drain";drain_gpu(decoders.front()->gpu());}
        update();
        r.completed=timeline.covered(r.requested)&&!r.closed&&r.produced==r.sets&&std::all_of(r.inputs.begin(),r.inputs.end(),[&](const Input& v){return v.decoded==r.sets;});
        if(r.closed)r.reasons.push_back("WINDOW_CLOSED");
        r.stage=r.completed?"complete":"incomplete";
    }catch(...){try{update();}catch(...){}throw;}
}
int wmain(int argc,wchar_t** argv){
    av_log_set_level(AV_LOG_QUIET);
    Report r;int status=0;
    try{
        require(argc>=6&&argc<=10,"usage: nstream.exe sw/hw/render/play seconds highres/legacy native/preview [--queue=0..3] input [input ...]");
        const std::wstring mode=argv[1],timer=argv[3],output=argv[4];
        require(mode==L"sw"||mode==L"hw"||mode==L"render"||mode==L"play","invalid mode");
        r.mode=mode==L"sw"?"sw":mode==L"hw"?"hw":mode==L"render"?"render":"play";
        size_t end=0;const std::wstring duration=argv[2];r.requested=std::stoi(duration,&end);
        require(end==duration.size()&&r.requested>0&&r.requested<=600,"invalid seconds");
        require(timer==L"highres"||timer==L"legacy","invalid timer");require(output==L"native"||output==L"preview","invalid output");
        r.preview=output==L"preview";
        int first_path=5;
        const std::wstring option=argv[5];
        if(option.rfind(L"--queue=",0)==0){
            const auto value=option.substr(8);
            require(value.size()==1&&value[0]>=L'0'&&value[0]<=L'3',"invalid queue depth");
            r.queue_depth=value[0]-L'0';++first_path;
        }
        require(argc-first_path>=1&&argc-first_path<=4,"NSTREAM_COUNT");
        std::vector<const wchar_t*> paths;for(int i=first_path;i<argc;++i)paths.push_back(argv[i]);
        run(paths,timer==L"legacy",r);status=r.completed?0:2;
    }catch(const std::exception& e){r.reasons.push_back(e.what());std::cerr<<"probe failed: "<<e.what()<<'\n';status=1;}
    r.evaluate();r.emit();return status;
}
