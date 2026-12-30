#include "native_engine.hpp"
#include "native_engine_probe_access.hpp"
#include <chrono>
#include <iostream>
#include <stdexcept>
#include <thread>

using namespace pixelscope::video;
using namespace std::chrono_literals;
static void check(bool value,const char* reason){if(!value)throw std::runtime_error(reason);}
template<class F>static void wait_until(NativeEngine& engine,F done){
    const auto start=std::chrono::steady_clock::now();
    while(!done(engine.snapshot())){
        check(std::chrono::steady_clock::now()-start<30s,"IDLE_TEST_TIMEOUT");
        engine.tick();std::this_thread::sleep_for(1ms);
    }
}
static void seek(NativeEngine& engine,size_t ordinal){
    engine.seek(ordinal);
    wait_until(engine,[&](const EngineSnapshot& s){
        return s.state==EngineState::paused&&s.position==ordinal;
    });
}
static uint64_t metric(NativeEngine& engine,const char* name){
    const auto json=engine.diagnostics_json();
    const std::string key=std::string("\"")+name+"\":";
    const auto at=json.find(key);check(at!=std::string::npos,"IDLE_TEST_MISSING_METRIC");
    return std::stoull(json.substr(at+key.size()));
}
int wmain(int argc,wchar_t** argv){
    try{
        check(argc>=2&&argc<=3,"usage: probe_idle_index_test [--long-gop] video [second-video]");
        const bool long_gop=argc==3&&std::wstring(argv[1])==L"--long-gop";
        const int first=long_gop?2:1;
        EngineOptions opts;opts.progressive=true;opts.idle_index=true;
        opts.mode=DecodeMode::software;opts.index_seconds=argc-first==1?0:3;
        for(int i=first;i<argc;++i)opts.inputs.emplace_back(argv[i]);
        NativeEngine engine;engine.open(opts);
        const auto opened=engine.snapshot();
        check(opened.indexed_sets==1&&opened.expected_sets>60,"IDLE_TEST_EXPECTED_FAST_SEED");
        seek(engine,0);
        const auto primed=engine.snapshot();
        // An idle pass changes only verified rows, not position, accepted
        // count, playback counters or generation.
        wait_until(engine,[&](const EngineSnapshot& s){
            check(s.position==primed.position&&s.accepted==primed.accepted&&
                s.generation==primed.generation&&!s.play_sets&&!s.play_presented,
                "IDLE_TEST_BACKGROUND_PRESENT_OR_GENERATION");
            return s.indexed_sets==s.expected_sets;
        });
        const auto end=engine.snapshot().expected_sets-1;
        // SW resolve_existing compares each target against the luma calculated
        // by the actual sequential decoder during indexing, not guessed PTS.
        const auto before=metric(engine,"request_decode_work");
        const auto seek_start=std::chrono::steady_clock::now();
        seek(engine,end-2);
        const auto warm_ms=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-seek_start).count();
        const auto work=metric(engine,"request_decode_work")-before;
        check(metric(engine,"idle_index_rows")>0&&!metric(engine,"idle_index_failures"),
            "IDLE_TEST_BACKGROUND_ACCOUNTING");
        if(!long_gop)check(work<(end-2)*opts.inputs.size(),"IDLE_TEST_DID_NOT_AVOID_PREFIX_DECODE");
        seek(engine,end);seek(engine,end/2);seek(engine,0);
        std::cout<<"warm far seek "<<warm_ms<<" ms, decoded "<<work<<" frames across "<<opts.inputs.size()<<" sources\n";
        engine.play();
        wait_until(engine,[](const EngineSnapshot& s){return s.play_accepted>=3;});
        engine.pause();
        check(engine.snapshot().state==EngineState::paused,"IDLE_TEST_PAUSE");
        engine.close();
        // Fresh session: start indexing, then issue a foreground command before
        // the idle grace expires. It must not accept a stale background result.
        engine.open(opts);seek(engine,0);engine.seek(end/2);
        wait_until(engine,[&](const EngineSnapshot& s){return s.state==EngineState::paused&&s.position==end/2;});
        check(engine.snapshot().accepted==2,"IDLE_TEST_STALE_ACCEPT");
        engine.close();
        if(argc==2&&!long_gop){
            engine.open(opts);
            ProbeAccess::limit_idle_for_test(engine,30);
            seek(engine,0);
            wait_until(engine,[](const EngineSnapshot& s){return s.indexed_sets==30;});
            const auto before_play=metric(engine,"request_decode_work");
            engine.play();
            wait_until(engine,[](const EngineSnapshot& s){return s.state==EngineState::ended;});
            const auto finished=engine.snapshot();
            check(finished.play_accepted==finished.expected_sets-1&&!finished.play_dropped,
                "IDLE_TEST_PARTIAL_PLAY_COUNT");
            check(metric(engine,"request_decode_work")-before_play<=finished.expected_sets+2,
                "IDLE_TEST_ORIGIN_REPLAY_DURING_PLAY");
            engine.close();
        }
        std::cout<<"idle indexing, exact far seek and foreground priority PASS\n";
        return 0;
    }catch(const std::exception& e){std::cerr<<e.what()<<'\n';return 1;}
}
