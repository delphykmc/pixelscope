#include "nstream_renderer.hpp"
#include "session_state.hpp"
#include <d3d11_4.h>
#include <thread>
#include <atomic>
#include <optional>
#include <limits>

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
struct NavResult {
    probe::NavRequest request;
    std::shared_ptr<const FrameSet> set;
    bool cache_hit=false;
    std::string error;
    int input=-1;
    uint64_t decoded=0;
    double service_ms=0;
};
struct NavReport {
    std::vector<NavInput> inputs;
    std::vector<double> latency,forward,backward,jump,cached,uncached;
    bool playback=false,play_complete=false,play_target=false,resume_verified=false;
    unsigned cache_mib=128,queue_depth=2;
    uint64_t cache_hits=0,cache_peak_bytes=0,cache_evictions=0,queue_peak=0,queue_full_waits=0;
    uint64_t play_sets=0,play_accepted=0,play_presented=0,play_dropped=0,play_empty_waits=0;
    double play_wall=0,play_prefill_ms=0;
    std::vector<size_t> accepted_ordinals;
    std::string mode="unknown",stage="arguments",error;
    bool completed=false,interactive=false,preview=false;
    int requested_seconds=10,active_input=-1;
    size_t indexed=0,requests=0,accepted=0,stale_results=0,sw_luma_checks=0,accepted_present=0;
    uint64_t decode_work=0;
    bool inflight_cancel_verified=false;
    double index_ms=0;
    void emit() const {
        auto sorted=latency;std::sort(sorted.begin(),sorted.end());
        auto q=[&](double p){return sorted.empty()?0.0:sorted[static_cast<size_t>(std::ceil(p*sorted.size()))-1];};
        std::cout<<std::boolalpha<<std::fixed<<std::setprecision(4)<<"{\"schema\":1,\"mode\":";Diagnostics::string(mode);
        std::cout<<",\"stage\":";Diagnostics::string(stage);
        auto timing=[&](const char* name,const std::vector<double>& values){
            auto a=values;std::sort(a.begin(),a.end());
            auto at=[&](double p){return a.empty()?0.0:a[static_cast<size_t>(std::ceil(p*a.size()))-1];};
            std::cout<<",\"" << name << "\":{\"count\":"<<a.size()<<",\"p50_ms\":"<<at(.5)<<",\"p95_ms\":"<<at(.95)<<",\"p99_ms\":"<<at(.99)<<",\"max_ms\":"<<at(1)<<'}';
        };
        timing("forward_step",forward);timing("backward_step",backward);timing("jump",jump);
        timing("cache_hit_latency",cached);timing("cache_miss_latency",uncached);
        std::cout<<",\"playback\":"<<playback<<",\"play_completed\":"<<play_complete
                 <<",\"playback_target_applicable\":"<<(playback&&mode=="render"&&!preview&&requested_seconds>=60&&!inputs.empty()&&inputs[0].diag.width==3840&&inputs[0].diag.height==2160)
                 <<",\"playback_target_met\":"<<play_target<<",\"cache_budget_mib\":"<<cache_mib
                 <<",\"cache_hits\":"<<cache_hits<<",\"cache_peak_bytes\":"<<cache_peak_bytes
                 <<",\"cache_evictions\":"<<cache_evictions<<",\"queue_depth\":"<<queue_depth
                 <<",\"queue_peak_sets\":"<<queue_peak<<",\"producer_full_waits\":"<<queue_full_waits
                 <<",\"resume_verified\":"<<resume_verified<<",\"play_sets\":"<<play_sets<<",\"play_accepted\":"<<play_accepted<<",\"play_presented\":"<<play_presented
                 <<",\"play_dropped\":"<<play_dropped<<",\"play_empty_waits\":"<<play_empty_waits
                 <<",\"play_wall_s\":"<<play_wall<<",\"play_present_fps\":"<<(play_wall>0?play_presented/play_wall:0)
                 <<",\"play_prefill_ms\":"<<play_prefill_ms;
        std::cout<<",\"completed\":"<<completed<<",\"interactive\":"<<interactive<<",\"preview\":"<<preview
                 <<",\"stream_count\":"<<inputs.size()<<",\"index_seconds\":"<<requested_seconds<<",\"indexed_sets\":"<<indexed
                 <<",\"index_ms\":"<<index_ms<<",\"requests\":"<<requests<<",\"accepted\":"<<accepted
                 <<",\"present_accepted\":"<<accepted_present<<",\"stale_results\":"<<stale_results
                 <<",\"inflight_cancel_verified\":"<<inflight_cancel_verified
                 <<",\"sw_luma_checks\":"<<sw_luma_checks<<",\"request_decode_work\":"<<decode_work
                 <<",\"latency_samples\":"<<latency.size()<<",\"seek_latency_p50_ms\":"<<q(.5)
                 <<",\"seek_latency_p95_ms\":"<<q(.95)<<",\"seek_latency_p99_ms\":"<<q(.99)<<",\"seek_latency_max_ms\":"<<q(1)
                 <<",\"active_input_index\":"<<active_input<<",\"rejected_reasons\":[";
        if(!error.empty())Diagnostics::string(error);
        std::cout<<"],\"accepted_ordinals\":[";
        for(size_t i=0;i<accepted_ordinals.size();++i){if(i)std::cout<<',';std::cout<<accepted_ordinals[i];}
        std::cout<<"],\"inputs\":[";
        for(size_t i=0;i<inputs.size();++i){
            if(i)std::cout<<',';const auto& in=inputs[i];
            std::cout<<"{\"index\":"<<i<<",\"indexed_frames\":"<<in.index.size()<<",\"width\":"<<in.diag.width<<",\"height\":"<<in.diag.height;
            std::cout<<",\"nominal_fps\":"<<(std::isfinite(in.diag.fps)?in.diag.fps:0);
            in.diag.fields();std::cout<<'}';
        }
        std::cout<<"]}\n";
    }
};
static int64_t checked_pts(AVFrame* f,const Diagnostics& d){
    require(f,"NAV_EARLY_EOF");require(f->width==d.width&&f->height==d.height,"NAV_SIZE_CHANGED");
    require(!(f->flags&AV_FRAME_FLAG_INTERLACED),"NAV_INTERLACED");
    require(f->best_effort_timestamp!=AV_NOPTS_VALUE,"NAV_MISSING_PTS");
    return f->best_effort_timestamp;
}
// SW fixture proof of visible 8-bit luma identity only; no GPU readback.
static uint64_t luma_hash(AVFrame* f){
    require(f->format==AV_PIX_FMT_YUV420P&&f->data[0]&&
            std::abs(static_cast<int64_t>(f->linesize[0]))>=f->width,"NAV_SW_LUMA_UNSUPPORTED");
    uint64_t h=14695981039346656037ull;
    for(int y=0;y<f->height;++y){
        const auto* row=f->data[0]+static_cast<ptrdiff_t>(y)*f->linesize[0];
        for(int x=0;x<f->width;++x){h^=row[x];h*=1099511628211ull;}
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
static void run(const std::vector<const wchar_t*>& paths,NavReport& r){
    const bool hw=r.mode!="sw",render=r.mode=="render";
    require(!r.interactive||render,"NAV_INTERACTIVE_REQUIRES_RENDER");
    r.inputs.resize(paths.size());std::vector<std::unique_ptr<Decoder>> dec;
    std::vector<double> rates;
    r.stage="open";
    for(size_t i=0;i<paths.size();++i){
        r.active_input=static_cast<int>(i);
        auto attr=GetFileAttributesW(paths[i]);require(attr!=INVALID_FILE_ATTRIBUTES&&!(attr&FILE_ATTRIBUTE_DIRECTORY),"NAV_INPUT_NOT_FILE");
        dec.push_back(std::make_unique<Decoder>(utf8(paths[i]),hw,render,r.requested_seconds,r.inputs[i].diag,
            hw&&i?dec.front()->device_ref():nullptr,hw?static_cast<int>(r.queue_depth+2+(r.cache_mib?2:0)):0));
        rates.push_back(r.inputs[i].diag.fps);
    }
    r.active_input=-1;r.stage="index";
    const auto& first=r.inputs.front().diag;
    for(auto& in:r.inputs)require(in.diag.width==first.width&&in.diag.height==first.height,"NAV_DIMENSIONS_MISMATCH");
    probe::NStreamTimeline timeline(rates);
    const auto expected=static_cast<size_t>(std::ceil(r.requested_seconds*first.fps-.01));
    require(expected>0&&expected<=18000,"NAV_INDEX_LIMIT");
    const auto begin=Clock::now();
    std::vector<double> normalized(paths.size());
    while(r.indexed<expected){
        for(size_t i=0;i<paths.size();++i){
            r.active_input=static_cast<int>(i);
            auto* frame=dec[i]->next();auto& in=r.inputs[i];
            const auto pts=checked_pts(frame,in.diag);
            normalized[i]=static_cast<double>(pts)*av_q2d(dec[i]->stream()->time_base);
            in.diag.observe(normalized[i]);in.index.append(pts);
            if(!hw)in.luma.push_back(luma_hash(frame));
        }
        timeline.accept(normalized);++r.indexed;
    }
    require(timeline.covered(r.requested_seconds),"NAV_INDEX_INCOMPLETE");
    if(hw)drain_gpu(dec.front()->gpu());
    r.index_ms=seconds(begin)*1000;r.active_input=-1;
    std::unique_ptr<Window> window;
    std::unique_ptr<NRenderer> renderer;
    if(hw){
        for(auto& d:dec)require(d->gpu()==dec.front()->gpu(),"NAV_DEVICE_MISMATCH");
        ComPtr<ID3D11Multithread> mt;
        hr(dec.front()->gpu()->device_context->QueryInterface(IID_PPV_ARGS(&mt)),"NAV multithread");
        mt->SetMultithreadProtected(TRUE);require(mt->GetMultithreadProtected()!=FALSE,"NAV_MULTITHREAD_PROTECTION");
    }
    if(render){
        r.stage="renderer_setup";const auto grid=probe::grid(static_cast<unsigned>(paths.size()),first.width,first.height,r.preview);
        const int w=static_cast<int>(std::min(1280u,grid.width));
        window=std::make_unique<Window>(w,std::max(1,static_cast<int>(w*grid.height/grid.width)),L"PixelScope Navigation | Space / Left Right / PgUp PgDn / Home End / Esc");
        window->navigation_enabled=r.interactive;window->paused=true;
        UINT vendor=0,adapter=0,streams=0,states=0;
        renderer=std::make_unique<NRenderer>(dec.front()->gpu(),window->handle,first.width,first.height,first.fps,static_cast<unsigned>(paths.size()),r.preview,vendor,adapter,streams,states);
    }
    const double first_time_base=av_q2d(dec.front()->stream()->time_base);
    probe::SessionQueue<NavResult> mailbox(r.queue_depth);
    probe::FrameCache<FrameSet> cache(2,uint64_t(r.cache_mib)*1024*1024);
    std::vector<std::optional<size_t>> position(paths.size());
    // Auto-only synchronization hook: park a real request after its first
    // decode, so cancellation is tested in-flight rather than as a race.
    std::atomic<bool> hold_after_decode{false};
    std::atomic<uint64_t> held_generation{0};
    std::thread worker([&]{
        while(auto request=mailbox.take()){
            NavResult result;result.request=*request;const auto started=Clock::now();
            bool cancelled=false;
            try{
                const auto target=request->ordinal;
                require(target<r.indexed,"NAV_OUT_OF_RANGE");
                // Cache contains only previously accepted complete, immutable sets.
                if(!hold_after_decode.load())result.set=cache.get(target);
                result.cache_hit=bool(result.set);
                if(result.cache_hit){
                    if(!hw)for(size_t i=0;i<dec.size();++i)
                        require(luma_hash(result.set->frames[i].get())==r.inputs[i].luma.at(target),"NAV_CACHE_LUMA_MISMATCH");
                }else{
                auto set=std::make_shared<FrameSet>();bool cacheable=true;
                for(size_t i=0;i<dec.size();++i){
                    result.input=static_cast<int>(i);
                    if(!mailbox.current(request->generation)){cancelled=true;break;}
                    const auto& in=r.inputs[i];
                    const auto wanted=in.index.at(target);
                    std::optional<size_t> previous;
                    if(position[i]&&*position[i]<target&&target-*position[i]<=30)previous=position[i];
                    else dec[i]->seek_to_pts(wanted);
                    // At most the verified prefix plus bounded pre-roll. No
                    // approximate substitution or "nearest" frame acceptance.
                    for(size_t work=0;;++work){
                        if(!mailbox.current(request->generation)){cancelled=true;break;}
                        require(work<r.indexed+18000,"NAV_SEEK_WORK_LIMIT");
                        auto* f=dec[i]->next();const auto pts=checked_pts(f,in.diag);++result.decoded;
                        if(hold_after_decode.load()){
                            held_generation.store(request->generation);
                            while(hold_after_decode.load()&&mailbox.current(request->generation))Sleep(1);
                            if(!mailbox.current(request->generation)){cancelled=true;break;}
                        }
                        if(pts<in.index.at(0)){require(!previous,"NAV_SEEK_REWIND");continue;}
                        const auto ordinal=in.index.find(pts);
                        require(ordinal.has_value()&&*ordinal<=target,"NAV_SEEK_OVERSHOT_OR_UNINDEXED");
                        require(!previous||*ordinal==*previous+1,"NAV_SEEK_DISCONTINUITY");
                        previous=ordinal;
                        if(*ordinal!=target)continue;
                        if(!hw)require(luma_hash(f)==in.luma.at(target),"NAV_SW_LUMA_MISMATCH");
                        FrameRef ref(av_frame_clone(f));require(ref!=nullptr,"NAV_FRAME_REF_FAILED");
                        const auto bytes=frame_bytes(f,hw);
                        if(!bytes)cacheable=false;else set->bytes+=bytes;
                        set->frames.push_back(std::move(ref));position[i]=target;break;
                    }
                    if(cancelled)break;
                }
                if(!cacheable)set->bytes=0;
                if(!cancelled)result.set=std::move(set);
                }
            }catch(const std::exception& e){result.error=e.what();}
            catch(...){result.error="NAV_UNKNOWN_WORKER_ERROR";}
            if(cancelled||!result.error.empty())for(auto& p:position)p.reset();
            if(cancelled){mailbox.abandon();continue;}
            result.service_ms=seconds(started)*1000;
            const bool failed=!result.error.empty();
            if(!mailbox.publish(request->generation,std::move(result),failed))for(auto& p:position)p.reset();
        }
    });
    auto stop=[&]{mailbox.stop();if(worker.joinable())worker.join();
        r.cache_peak_bytes=cache.peak_bytes();r.cache_evictions=cache.evictions();
        r.queue_peak=mailbox.peak();r.queue_full_waits=mailbox.full_waits();};
    try{
        r.stage="navigation";size_t current=0,desired=0,range_end=0;
        bool has_current=false,pending=false,playing=false,clock_started=false;
        uint64_t generation=0;Time issued=Clock::now(),epoch=issued;
        const size_t last=r.indexed-1,mid=last/2;
        const double period=1.0/first.fps;
        size_t play_start=0;
        probe::DeadlineWait waiter(false);
        auto start_range=[&](size_t target,size_t end,bool paced){
            desired=target;range_end=end;generation=mailbox.start(target,end);
            issued=Clock::now();pending=true;playing=paced;clock_started=false;play_start=target;++r.requests;
        };
        auto issue=[&](size_t target){start_range(target,target,false);};
        auto cancel=[&]{mailbox.cancel();pending=false;playing=false;clock_started=false;desired=current;};
        auto add=[](std::vector<double>& v,double ms){if(v.size()<4096)v.push_back(ms);};
        auto accept=[&](bool paced,bool drop){
            auto result=mailbox.poll();if(!result)return false;
            if(!pending||result->request.generation!=generation||result->request.ordinal!=desired){
                ++r.stale_results;throw std::runtime_error("NAV_STALE_RESULT");
            }
            r.active_input=result->input;
            if(!result->error.empty())throw std::runtime_error(result->error);
            require(result->set&&result->set->frames.size()==paths.size(),"NAV_INCOMPLETE_SET");
            r.decode_work+=result->decoded;
            if(paced)++r.play_sets;
            if(drop){++r.play_dropped;}
            else {
                if(render){
                    std::vector<AVFrame*> frames;for(const auto& f:result->set->frames)frames.push_back(f.get());
                    renderer->draw(frames,static_cast<UINT>(r.accepted));renderer->present(paced);++r.accepted_present;
                }
                if(paced){++r.play_accepted;if(render)++r.play_presented;}
                if(!hw)r.sw_luma_checks+=paths.size();
                if(result->cache_hit)++r.cache_hits;
                cache.put(desired,result->set->bytes,result->set);
                if(!paced){
                    const auto ms=seconds(issued)*1000;add(r.latency,ms);
                    if(result->cache_hit)add(r.cached,ms);else add(r.uncached,ms);
                    if(has_current&&desired==current+1)add(r.forward,ms);
                    else if(has_current&&current>0&&desired+1==current)add(r.backward,ms);
                    else add(r.jump,ms);
                }
                current=desired;has_current=true;++r.accepted;
                if(r.accepted_ordinals.size()<128)r.accepted_ordinals.push_back(current);
            }
            if(desired==range_end)pending=false;else ++desired;
            r.active_input=-1;return true;
        };
        auto wait=[&]{
            while(pending){
                if(window){window->pump();require(!window->closed,"NAV_WINDOW_CLOSED");}
                if(accept(false,false))break;
                require(seconds(issued)<30,"NAV_REQUEST_TIMEOUT");waiter.wait(.001);
            }
        };
        // For continuous playback, reserve two complete sets before starting an
        // absolute clock. Do not rebase the deadline after each accepted frame.
        auto playback_tick=[&]{
            if(!pending)return;
            if(!clock_started){
                const auto need=std::min<size_t>(r.queue_depth,range_end-desired+1);
                // An error result terminates the producer early; do not wait
                // indefinitely for a full queue before surfacing its error.
                if(mailbox.size()<need&&!mailbox.failed()){
                    require(seconds(issued)<30,"NAV_PREFILL_TIMEOUT");waiter.wait(.002);return;
                }
                r.play_prefill_ms+=seconds(issued)*1000;epoch=Clock::now();clock_started=true;
            }
            const double target=(r.inputs[0].index.at(desired)-r.inputs[0].index.at(play_start))*first_time_base;
            const double elapsed=seconds(epoch);
            if(elapsed<target){waiter.wait(std::min(.01,target-elapsed));return;}
            if(!mailbox.size()){
                ++r.play_empty_waits;
                require(elapsed-target<30,"NAV_PLAYBACK_TIMEOUT");waiter.wait(.001);return;
            }
            accept(true,render&&elapsed-target>=period);
        };
        auto finish_play=[&]{
            if(!clock_started)return;
            const double finish=(r.inputs[0].index.at(range_end)-r.inputs[0].index.at(play_start))*first_time_base+period;
            while(seconds(epoch)<finish){
                if(window){window->pump();if(window->closed&&r.interactive)break;require(!window->closed,"NAV_WINDOW_CLOSED");}
                if(window&&r.interactive&&(window->paused||!window->navigation_keys.empty()))break;
                waiter.wait(std::min(.01,finish-seconds(epoch)));
            }
            r.play_wall+=seconds(epoch);clock_started=false;playing=false;
        };
        if(!r.interactive){
            for(size_t target:{size_t(0),mid,mid+1,mid,last,size_t(0),last-1,size_t(1)}){issue(target);wait();}
            issue(last);issue(0);issue(mid);wait();
            hold_after_decode.store(true);issue(last);
            while(held_generation.load()!=generation){
                if(window){window->pump();require(!window->closed,"NAV_WINDOW_CLOSED");}
                require(seconds(issued)<30,"NAV_CANCEL_TEST_TIMEOUT");waiter.wait(.001);
            }
            cancel();hold_after_decode.store(false);r.inflight_cancel_verified=true;
            require(!mailbox.poll(),"NAV_CANCELLED_RESULT");
            issue(current+1);wait();issue(current+1);wait();
            require(r.accepted==11&&current==mid+2&&r.stale_results==0,"NAV_AUTO_ACCOUNTING");
            if(r.playback){
                r.stage="resume_test";
                // Resume a multi-frame async range from the last committed
                // navigation ordinal, then restart the full timed benchmark.
                const size_t resume_end=std::min(last,current+4);
                if(current<resume_end){
                    const auto count=resume_end-current;
                    start_range(current+1,resume_end,true);
                    while(pending){
                        if(window){window->pump();require(!window->closed,"NAV_WINDOW_CLOSED");}
                        playback_tick();
                    }
                    finish_play();
                    r.resume_verified=current==resume_end&&r.play_accepted==count&&r.play_dropped==0;
                }
                r.play_sets=r.play_accepted=r.play_presented=r.play_dropped=r.play_empty_waits=0;
                r.play_wall=r.play_prefill_ms=0;
                r.stage="playback";start_range(0,last,true);
                while(pending){
                    if(window){window->pump();require(!window->closed,"NAV_WINDOW_CLOSED");}
                    playback_tick();
                }
                finish_play();
                r.play_complete=r.play_sets==r.indexed&&r.play_accepted+r.play_dropped==r.play_sets;
                require(r.play_complete,"NAV_PLAY_ACCOUNTING");
                r.play_target=render&&!r.preview&&first.width==3840&&first.height==2160&&r.requested_seconds>=60&&
                    r.resume_verified&&r.play_wall>=r.requested_seconds-.001&&r.play_dropped==0&&
                    std::abs(r.play_presented/r.play_wall-first.fps)<=first.fps*.005;
            }
        }else{
            issue(0);bool was_paused=true;
            while(!window->closed){
                window->pump();if(window->closed)break;
                if(!window->navigation_keys.empty()){
                    size_t target=(!playing&&pending)?desired:(has_current?current:0);
                    for(auto key:window->navigation_keys){
                        if(key==VK_LEFT)target=target?target-1:0;
                        if(key==VK_RIGHT)target=std::min(last,target+1);
                        if(key==VK_PRIOR)target=target>30?target-30:0;
                        if(key==VK_NEXT)target=std::min(last,target+30);
                        if(key==VK_HOME)target=0;
                        if(key==VK_END)target=last;
                    }
                    window->navigation_keys.clear();window->paused=true;
                    if(clock_started)r.play_wall+=seconds(epoch);
                    issue(target);was_paused=true;
                }else if(window->paused&&!was_paused&&playing){
                    if(clock_started)r.play_wall+=seconds(epoch);cancel();
                }
                if(!window->paused&&was_paused&&!pending){
                    if(!has_current)start_range(0,last,true);
                    else if(current<last)start_range(current+1,last,true);
                    else window->paused=true;
                }
                was_paused=window->paused;
                if(playing){
                    playback_tick();
                    if(!pending){finish_play();window->paused=true;was_paused=true;}
                }else if(pending){
                    if(accept(false,false)){
                        if(!window->paused&&current<last)start_range(current+1,last,true);
                        else if(!window->paused)window->paused=true;
                    }else{
                        require(seconds(issued)<30,"NAV_REQUEST_TIMEOUT");waiter.wait(.001);
                    }
                }else waiter.wait(.01);
            }
            if(clock_started)r.play_wall+=seconds(epoch);
            require(has_current,"NAV_NO_ACCEPTED_FRAME");
        }
        stop();if(hw)drain_gpu(dec.front()->gpu());
        r.completed=true;r.stage="complete";
    }catch(...){stop();throw;}
}
int wmain(int argc,wchar_t** argv){
    av_log_set_level(AV_LOG_QUIET);NavReport r;int status=0;
    try{
        require(argc>=6&&argc<=10,"usage: navigation.exe sw/hw/render index_seconds native/preview auto/interactive/play [--cache-mib=N] input [input...]");
        const std::wstring mode=argv[1],output=argv[3],action=argv[4],duration=argv[2];
        require(mode==L"sw"||mode==L"hw"||mode==L"render","NAV_INVALID_MODE");
        r.mode=mode==L"sw"?"sw":mode==L"hw"?"hw":"render";
        size_t end=0;r.requested_seconds=std::stoi(duration,&end);
        require(end==duration.size()&&r.requested_seconds>=1&&r.requested_seconds<=600,"NAV_INVALID_DURATION");
        require(output==L"native"||output==L"preview","NAV_INVALID_OUTPUT");
        require(action==L"auto"||action==L"interactive"||action==L"play","NAV_INVALID_ACTION");
        r.playback=action==L"play";
        r.preview=output==L"preview";r.interactive=action==L"interactive";
        int first_path=5;
        const std::wstring option=argv[5];
        if(option.rfind(L"--cache-mib=",0)==0){
            const auto value=option.substr(12);size_t consumed=0;const int amount=std::stoi(value,&consumed);
            require(consumed==value.size()&&amount>=0&&amount<=128,"NAV_CACHE_BUDGET");
            r.cache_mib=static_cast<unsigned>(amount);++first_path;
        }
        require(argc-first_path>=1&&argc-first_path<=4,"NAV_STREAM_COUNT");
        std::vector<const wchar_t*> paths;for(int i=first_path;i<argc;++i)paths.push_back(argv[i]);
        run(paths,r);
    }catch(const std::exception& e){r.error=e.what();std::cerr<<"probe failed: "<<e.what()<<'\n';status=1;}
    r.emit();return status;
}
