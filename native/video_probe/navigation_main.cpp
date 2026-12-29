#include "native_engine.hpp"
#include "native_engine_probe_access.hpp"
#include "probe_core.hpp"
#include "nstream_timing.hpp"
#include <future>
#include <thread>

using namespace pixelscope::video;

static bool active(EngineState state){return state==EngineState::seeking||state==EngineState::playing;}
static void ensure_window(NativeEngine& engine,std::unique_ptr<Window>& window,const EngineOptions& options,bool interactive){
    if(options.mode!=DecodeMode::render)return;
    const auto info=engine.snapshot();
    if(!window){
        const auto grid=options.inputs.size()==1?probe::Grid{1,1,info.width,info.height}:
            probe::grid(static_cast<unsigned>(options.inputs.size()),info.width,info.height,options.preview);
        const int w=static_cast<int>(std::min(1280u,grid.width));
        window=std::make_unique<Window>(w,std::max(1,static_cast<int>(w*grid.height/grid.width)),
            L"PixelScope Native Engine | Space / Left Right / PgUp PgDn / Home End / Esc");
        window->navigation_enabled=interactive;window->paused=true;
    }
    engine.attach_renderer(window->handle);
}
static void pump(Window* window){
    if(window){window->pump();require(!window->closed,"NAV_WINDOW_CLOSED");}
}
template<class Predicate>static void wait_until(NativeEngine& engine,Window* window,probe::DeadlineWait& timer,
                                                Predicate done,double timeout){
    const auto begin=Clock::now();
    while(!done()){
        pump(window);require(seconds(begin)<timeout,"ENGINE_HOST_WAIT_TIMEOUT");
        const auto delay=engine.tick();if(delay>0)timer.wait(delay);
    }
}
static void wait_idle(NativeEngine& engine,Window* window,probe::DeadlineWait& timer,double timeout=30){
    wait_until(engine,window,timer,[&]{return !active(engine.snapshot().state);},timeout);
}
static void wait_held(NativeEngine& engine,Window* window,probe::DeadlineWait& timer){
    const auto begin=Clock::now();
    while(!ProbeAccess::cancel_test_held(engine)){
        pump(window);require(seconds(begin)<30,"NAV_CANCEL_TEST_TIMEOUT");timer.wait(.001);
    }
}
static void automatic(NativeEngine& engine,Window* window,bool playback,int index_seconds){
    probe::DeadlineWait timer(false);
    const auto last=engine.snapshot().indexed_sets-1,mid=last/2;
    auto seek=[&](size_t ordinal){engine.seek(ordinal);wait_idle(engine,window,timer);};
    for(size_t target:{size_t(0),mid,mid+1,mid,last,size_t(0),last-1,size_t(1)})seek(target);
    engine.seek(last);engine.seek(0);seek(mid);
    ProbeAccess::cancel_test_arm(engine);engine.seek(last);
    wait_held(engine,window,timer);ProbeAccess::cancel_test_finish(engine);
    seek(*engine.snapshot().position+1);seek(*engine.snapshot().position+1);
    auto info=engine.snapshot();
    require(info.accepted==11&&info.position==mid+2,"NAV_AUTO_ACCOUNTING");
    if(playback){
        const size_t resume_end=std::min(last,*info.position+4);
        if(*info.position<resume_end){
            const auto count=resume_end-*info.position;
            ProbeAccess::play_range(engine,*info.position+1,resume_end);wait_idle(engine,window,timer);
            info=engine.snapshot();
            ProbeAccess::mark_resume(engine,info.position==resume_end&&info.play_accepted==count&&info.play_dropped==0);
        }
        ProbeAccess::reset_play_metrics(engine);
        ProbeAccess::play_range(engine,0,last);
        wait_idle(engine,window,timer,index_seconds+60.0);
        ProbeAccess::evaluate_playback(engine);
    }
}
static void interactive(NativeEngine& engine,Window& window){
    probe::DeadlineWait timer(false);
    const auto last=engine.snapshot().indexed_sets-1;
    engine.seek(0);
    bool was_paused=true;
    while(!window.closed){
        window.pump();if(window.closed)break;
        auto info=engine.snapshot();
        if(!window.navigation_keys.empty()){
            size_t target=info.state==EngineState::seeking&&info.target?*info.target:info.position.value_or(0);
            for(auto key:window.navigation_keys){
                if(key==VK_LEFT)target=target?target-1:0;
                if(key==VK_RIGHT)target=std::min(last,target+1);
                if(key==VK_PRIOR)target=target>30?target-30:0;
                if(key==VK_NEXT)target=std::min(last,target+30);
                if(key==VK_HOME)target=0;
                if(key==VK_END)target=last;
            }
            window.navigation_keys.clear();window.paused=true;engine.seek(target);was_paused=true;
        }else if(window.paused&&!was_paused&&info.state==EngineState::playing){
            engine.pause();
        }
        info=engine.snapshot();
        if(!window.paused&&was_paused&&info.state!=EngineState::seeking){
            if(!info.position||*info.position<last)engine.play();
            else window.paused=true; // preserve prior end-of-prefix UI behavior
        }
        was_paused=window.paused;
        info=engine.snapshot();
        const auto before=info.state;
        const auto delay=engine.tick();
        info=engine.snapshot();
        if(before==EngineState::playing&&info.state==EngineState::ended){window.paused=true;was_paused=true;}
        if(before==EngineState::seeking&&info.state==EngineState::paused&&!window.paused){
            if(info.position&&*info.position<last)engine.play();
            else window.paused=true;
        }
        if(delay>0)timer.wait(delay);
    }
    require(engine.snapshot().position.has_value(),"NAV_NO_ACCEPTED_FRAME");
}
template<class F>static void rejection(F f,unsigned& count){
    bool rejected=false;
    try{f();}catch(const std::logic_error&){rejected=true;}
    require(rejected,"ENGINE_EXPECTED_REJECTION");++count;
}
static void lifecycle(NativeEngine& engine,std::unique_ptr<Window>& window,const EngineOptions& options,unsigned cycles){
    probe::DeadlineWait timer(false);unsigned rejected=0;
    rejection([&]{engine.play();},rejected);
    auto bad=options;if(bad.inputs.size()==1)bad.inputs.emplace_back();else bad.inputs.back().clear();
    bool failed_open=false;
    try{engine.open(bad);}catch(const std::exception&){failed_open=engine.snapshot().state==EngineState::faulted;}
    require(failed_open,"ENGINE_EXPECTED_OPEN_FAILURE");
    rejection([&]{engine.open(options);},rejected);
    engine.close();engine.close();
    require(engine.snapshot().state==EngineState::closed,"ENGINE_FAILED_OPEN_CLOSE");
    bool close_inflight=false;double stop_ms=0,close_ms=0;
    for(unsigned n=0;n<cycles;++n){
        engine.open(options);
        auto info=engine.snapshot();
        require(info.state==EngineState::ready&&!info.position&&info.indexed_sets>=30&&!info.accepted&&!info.generation&&info.error.empty(),"ENGINE_OPEN_STATE");
        rejection([&]{engine.open(options);},rejected);
        if(options.mode==DecodeMode::render)rejection([&]{engine.seek(0);},rejected);
        ensure_window(engine,window,options,false);
        rejection([&]{engine.seek(info.indexed_sets);},rejected);
        auto other=std::async(std::launch::async,[&]{
            try{engine.snapshot();}catch(const std::logic_error&){return true;}return false;
        });
        require(other.get(),"ENGINE_OWNER_GUARD");++rejected;
        engine.seek(0);wait_idle(engine,window.get(),timer);
        require(engine.snapshot().position==0&&engine.snapshot().state==EngineState::paused,"ENGINE_SEEK_STATE");
        engine.play();wait_until(engine,window.get(),timer,[&]{return engine.snapshot().play_accepted>=1;},30);
        engine.pause();info=engine.snapshot();
        require(info.state==EngineState::paused&&info.position.has_value(),"ENGINE_PAUSE_STATE");
        timer.wait(.01);engine.tick();
        require(engine.snapshot().accepted==info.accepted&&engine.snapshot().position==info.position,"ENGINE_PAUSE_STALE");
        // Stop while decode is actually in flight; generation and logical position reset.
        ProbeAccess::cancel_test_arm(engine);engine.seek(info.indexed_sets-1);wait_held(engine,window.get(),timer);
        rejection([&]{engine.play();},rejected);
        const auto held=engine.snapshot().generation;const auto stop_begin=Clock::now();
        engine.stop();stop_ms=std::max(stop_ms,seconds(stop_begin)*1000);info=engine.snapshot();
        require(info.state==EngineState::ready&&!info.position&&!info.target&&info.generation>held,"ENGINE_STOP_STATE");
        timer.wait(.01);engine.tick();
        require(engine.snapshot().accepted==info.accepted,"ENGINE_STOP_STALE");
        engine.play();wait_until(engine,window.get(),timer,[&]{return engine.snapshot().accepted>info.accepted;},30);
        require(engine.snapshot().position==0,"ENGINE_RESTART_POSITION");
        engine.stop();
        // Reach end of a short range on the final cycle and verify the
        // public play transition restarts from ordinal zero, not the tail.
        if(n+1==cycles){
            const size_t last=info.indexed_sets-1;
            engine.seek(last-1);wait_idle(engine,window.get(),timer);
            engine.play();wait_idle(engine,window.get(),timer);
            require(engine.snapshot().state==EngineState::ended,"ENGINE_END_STATE");
            const auto previous=engine.snapshot().accepted;
            engine.play();
            wait_until(engine,window.get(),timer,[&]{return engine.snapshot().accepted>previous;},30);
            require(engine.snapshot().position==0,"ENGINE_END_RESTART");
            engine.stop();
        }
        // Deterministic in-flight close: use the real decoder barrier, not a timing race.
        ProbeAccess::cancel_test_arm(engine);engine.seek(info.indexed_sets-1);wait_held(engine,window.get(),timer);
        const auto close_begin=Clock::now();engine.close();close_ms=std::max(close_ms,seconds(close_begin)*1000);engine.close();
        info=engine.snapshot();require(info.state==EngineState::closed&&!info.position&&!info.renderer_attached&&!info.indexed_sets,"ENGINE_CLOSE_STATE");
        close_inflight=true;
    }
    ProbeAccess::mark_lifecycle(engine,cycles,rejected,failed_open,close_inflight,stop_ms,close_ms);
}
int wmain(int argc,wchar_t** argv){
    av_log_set_level(AV_LOG_QUIET);
    std::unique_ptr<Window> window; // outlives engine/borrowed HWND
    NativeEngine engine;int status=0;
    try{
        require(argc>=6&&argc<=11,"usage: navigation.exe sw/hw/render index_seconds native/preview auto/interactive/play/lifecycle [--cache-mib=N] [--cycles=N] input [input...]");
        EngineOptions options;
        const std::wstring mode=argv[1],output=argv[3],action=argv[4],duration=argv[2];
        require(mode==L"sw"||mode==L"hw"||mode==L"render","NAV_INVALID_MODE");
        options.mode=mode==L"sw"?DecodeMode::software:mode==L"hw"?DecodeMode::hardware:DecodeMode::render;
        size_t end=0;options.index_seconds=std::stoi(duration,&end);
        require(end==duration.size()&&options.index_seconds>=1&&options.index_seconds<=600,"NAV_INVALID_DURATION");
        require(output==L"native"||output==L"preview","NAV_INVALID_OUTPUT");
        require(action==L"auto"||action==L"interactive"||action==L"play"||action==L"lifecycle","NAV_INVALID_ACTION");
        options.preview=output==L"preview";
        const bool is_interactive=action==L"interactive",is_playback=action==L"play";
        ProbeAccess::configure(engine,is_interactive,is_playback);
        int first_path=5;unsigned cycles=3;bool seen_cache=false,seen_cycles=false;
        for(;first_path<argc;++first_path){
            const std::wstring option=argv[first_path];size_t consumed=0;
            if(option.rfind(L"--cache-mib=",0)==0&&!seen_cache){
                const auto value=option.substr(12);const int amount=std::stoi(value,&consumed);
                require(consumed==value.size()&&amount>=0&&amount<=128,"NAV_CACHE_BUDGET");
                options.cache_mib=static_cast<unsigned>(amount);seen_cache=true;
            }else if(option.rfind(L"--cycles=",0)==0&&!seen_cycles&&action==L"lifecycle"){
                const auto value=option.substr(9);const int amount=std::stoi(value,&consumed);
                require(consumed==value.size()&&amount>=1&&amount<=10,"ENGINE_CYCLE_LIMIT");
                cycles=static_cast<unsigned>(amount);seen_cycles=true;
            }else break;
        }
        require(argc-first_path>=1&&argc-first_path<=4,"NAV_STREAM_COUNT");
        for(int i=first_path;i<argc;++i)options.inputs.emplace_back(argv[i]);
        if(action==L"lifecycle")lifecycle(engine,window,options,cycles);
        else{
            engine.open(options);ensure_window(engine,window,options,is_interactive);
            if(is_interactive)interactive(engine,*window);
            else automatic(engine,window.get(),is_playback,options.index_seconds);
            engine.close();
        }
        ProbeAccess::complete(engine);
    }catch(const std::exception& e){
        ProbeAccess::record_error(engine,e.what());
        try{engine.close();}catch(...){}
        std::cerr<<"probe failed: "<<e.what()<<'\n';status=1;
    }
    std::cout<<engine.diagnostics_json();return status;
}
