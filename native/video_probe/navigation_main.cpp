#include "nstream_renderer.hpp"
#include "navigation_state.hpp"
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
struct NavResult {
    probe::NavRequest request;
    std::vector<FrameRef> frames;
    std::string error;
    int input=-1;
    uint64_t decoded=0;
    double service_ms=0;
};
struct NavReport {
    std::vector<NavInput> inputs;
    std::vector<double> latency;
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
            hw&&i?dec.front()->device_ref():nullptr,hw?2:0));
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
    probe::NavigationMailbox<NavResult> mailbox;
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
                for(size_t i=0;i<dec.size();++i){
                    result.input=static_cast<int>(i);
                    if(!mailbox.current(request->generation)){cancelled=true;break;}
                    const auto& in=r.inputs[i];
                    const auto wanted=in.index.at(target);
                    std::optional<size_t> previous;
                    if(position[i]&&*position[i]+1==target)previous=position[i];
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
                        result.frames.push_back(std::move(ref));position[i]=target;break;
                    }
                    if(cancelled)break;
                }
            }catch(const std::exception& e){result.error=e.what();}
            catch(...){result.error="NAV_UNKNOWN_WORKER_ERROR";}
            if(cancelled||!result.error.empty())for(auto& p:position)p.reset();
            if(cancelled)continue;
            result.service_ms=seconds(started)*1000;
            if(!mailbox.publish(request->generation,std::move(result)))for(auto& p:position)p.reset();
        }
    });
    auto stop=[&]{mailbox.stop();if(worker.joinable())worker.join();};
    try{
        r.stage="navigation";size_t current=0,desired=0;bool has_current=false,pending=false;
        uint64_t generation=0;Time issued=Clock::now();
        auto issue=[&](size_t target){desired=target;generation=mailbox.submit(target);issued=Clock::now();pending=true;++r.requests;};
        auto accept=[&]{
            auto result=mailbox.poll();if(!result)return false;
            if(!pending||result->request.generation!=generation||result->request.ordinal!=desired){
                ++r.stale_results;throw std::runtime_error("NAV_STALE_RESULT");
            }
            r.active_input=result->input;
            if(!result->error.empty())throw std::runtime_error(result->error);
            require(result->frames.size()==paths.size(),"NAV_INCOMPLETE_SET");
            if(render){
                std::vector<AVFrame*> frames;for(auto& f:result->frames)frames.push_back(f.get());
                renderer->draw(frames,static_cast<UINT>(r.accepted));renderer->present(false);++r.accepted_present;
            }
            if(!hw)r.sw_luma_checks+=paths.size();
            r.decode_work+=result->decoded;current=desired;has_current=true;pending=false;++r.accepted;
            if(r.latency.size()<4096)r.latency.push_back(seconds(issued)*1000);
            if(r.accepted_ordinals.size()<128)r.accepted_ordinals.push_back(current);
            r.active_input=-1;return true;
        };
        auto wait=[&]{
            while(pending){
                if(window){window->pump();require(!window->closed,"NAV_WINDOW_CLOSED");}
                if(accept())break;
                require(seconds(issued)<30,"NAV_REQUEST_TIMEOUT");Sleep(1);
            }
        };
        const size_t last=r.indexed-1,mid=last/2;
        if(!r.interactive){
            for(size_t target:{size_t(0),mid,mid+1,mid,last,size_t(0),last-1,size_t(1)}){
                issue(target);wait();
            }
            // Burst supersession: only the final generation may publish.
            issue(last);issue(0);issue(mid);wait();
            // Cancel an outstanding seek (pause), then resume from the next
            // committed ordinal rather than the superseded seek's target.
            hold_after_decode.store(true);issue(last);
            while(held_generation.load()!=generation){
                if(window){window->pump();require(!window->closed,"NAV_WINDOW_CLOSED");}
                require(seconds(issued)<30,"NAV_CANCEL_TEST_TIMEOUT");Sleep(1);
            }
            mailbox.cancel();pending=false;hold_after_decode.store(false);
            r.inflight_cancel_verified=true;
            require(!mailbox.poll(),"NAV_CANCELLED_RESULT");
            issue(current+1);wait();issue(current+1);wait();
            require(r.accepted==11&&current==mid+2&&r.stale_results==0,"NAV_AUTO_ACCOUNTING");
        }else{
            issue(0);bool was_paused=true;auto next_due=Clock::now();
            while(!window->closed){
                window->pump();if(window->closed)break;
                if(!window->navigation_keys.empty()){
                    size_t target=pending?desired:(has_current?current:0);
                    for(auto key:window->navigation_keys){
                        if(key==VK_LEFT)target=target?target-1:0;
                        if(key==VK_RIGHT)target=std::min(last,target+1);
                        if(key==VK_PRIOR)target=target>30?target-30:0;
                        if(key==VK_NEXT)target=std::min(last,target+30);
                        if(key==VK_HOME)target=0;
                        if(key==VK_END)target=last;
                    }
                    window->navigation_keys.clear();
                    window->paused=true;issue(target);was_paused=true;
                }else if(window->paused&&!was_paused&&pending){
                    mailbox.cancel();pending=false;desired=current;
                }
                if(!window->paused&&was_paused)next_due=Clock::now();
                was_paused=window->paused;
                if(accept())next_due=Clock::now()+std::chrono::duration_cast<Clock::duration>(std::chrono::duration<double>(1.0/first.fps));
                if(pending)require(seconds(issued)<30,"NAV_REQUEST_TIMEOUT");
                if(!window->paused&&!pending&&Clock::now()>=next_due){
                    if(!has_current)issue(0);
                    else if(current<last)issue(current+1);
                    else window->paused=true;
                }
                Sleep(1);
            }
            require(has_current,"NAV_NO_ACCEPTED_FRAME");
        }
        stop();if(hw)drain_gpu(dec.front()->gpu());
        r.completed=true;r.stage="complete";
    }catch(...){stop();throw;}
}
int wmain(int argc,wchar_t** argv){
    av_log_set_level(AV_LOG_QUIET);NavReport r;int status=0;
    try{
        require(argc>=6&&argc<=9,"usage: navigation.exe sw/hw/render index_seconds native/preview auto/interactive input [input...]");
        const std::wstring mode=argv[1],output=argv[3],action=argv[4],duration=argv[2];
        require(mode==L"sw"||mode==L"hw"||mode==L"render","NAV_INVALID_MODE");
        r.mode=mode==L"sw"?"sw":mode==L"hw"?"hw":"render";
        size_t end=0;r.requested_seconds=std::stoi(duration,&end);
        require(end==duration.size()&&r.requested_seconds>=1&&r.requested_seconds<=600,"NAV_INVALID_DURATION");
        require(output==L"native"||output==L"preview","NAV_INVALID_OUTPUT");
        require(action==L"auto"||action==L"interactive","NAV_INVALID_ACTION");
        r.preview=output==L"preview";r.interactive=action==L"interactive";
        std::vector<const wchar_t*> paths;for(int i=5;i<argc;++i)paths.push_back(argv[i]);
        run(paths,r);
    }catch(const std::exception& e){r.error=e.what();std::cerr<<"probe failed: "<<e.what()<<'\n';status=1;}
    r.emit();return status;
}
