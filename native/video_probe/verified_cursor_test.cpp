#include "native_engine.hpp"
#include <chrono>
#include <iostream>
#include <stdexcept>
#include <thread>
using namespace pixelscope::video;
using namespace std::chrono_literals;
static void check(bool ok,const char* reason){if(!ok)throw std::runtime_error(reason);}
static uint64_t metric(NativeEngine& e,const char* name){
    const auto json=e.diagnostics_json(),key=std::string("\"")+name+"\":";
    const auto at=json.find(key);check(at!=std::string::npos,"CURSOR_TEST_MISSING_METRIC");
    return std::stoull(json.substr(at+key.size()));
}
template<class F>static void wait_until(NativeEngine& e,F done){
    const auto start=std::chrono::steady_clock::now();
    for(;;){
        const auto s=e.snapshot();
        if(s.state==EngineState::faulted)throw std::runtime_error(s.error);
        if(done(s))return;
        check(std::chrono::steady_clock::now()-start<30s,"CURSOR_TEST_TIMEOUT");
        e.tick();std::this_thread::sleep_for(1ms);
    }
}
static void seek(NativeEngine& e,size_t ordinal){
    e.seek(ordinal);
    wait_until(e,[&](const EngineSnapshot& s){return s.state==EngineState::paused&&s.position==ordinal;});
}
int wmain(int argc,wchar_t** argv){
    try{
        check(argc>=2&&argc<=6,"usage: probe_verified_cursor_test [--long-gop] video [video ...]");
        const bool long_gop=std::wstring(argv[1])==L"--long-gop";
        const int first_arg=long_gop?2:1;
        check(argc>first_arg&&argc-first_arg<=4,"CURSOR_TEST_SOURCE_COUNT");
        EngineOptions opts;opts.mode=DecodeMode::software;opts.progressive=true;opts.index_seconds=0;
        opts.phone_compare=argc-first_arg>1;
        for(int i=first_arg;i<argc;++i)opts.inputs.emplace_back(argv[i]);
        NativeEngine e;e.open(opts);
        const auto expected=e.snapshot().expected_sets,streams=opts.inputs.size();
        check(expected>=40&&e.snapshot().indexed_sets==1,"CURSOR_TEST_OPEN");
        // User sequence: verify a distant frame, jump backwards, then play
        // through the original frontier. No extra origin replay before first
        // Present/accept or at the boundary. Check work rather than CI timing.
        const auto far=expected*3/4,back=expected/2;
        seek(e,far);
        check(e.snapshot().indexed_sets==far+1,"CURSOR_TEST_FAR");
        seek(e,back);
        check(e.snapshot().indexed_sets==far+1,"CURSOR_TEST_REWIND_PREFIX");
        check(metric(e,"navigation_codec_opens")==streams&&metric(e,"navigation_cursor_reads")>=streams,
              "CURSOR_TEST_SECONDARY_NOT_USED");
        const auto before=metric(e,"request_decode_work");
        const auto origin_before=metric(e,"origin_replay_work");
        e.play();
        wait_until(e,[](const EngineSnapshot& s){return s.play_accepted>=1;});
        const auto first=e.snapshot();
        check(first.position==back+1&&first.indexed_sets==far+1,"CURSOR_TEST_FIRST_PLAY_POSITION");
        check(metric(e,"request_decode_work")-before<=streams*2,"CURSOR_TEST_POSITION_PROPORTIONAL_PREFILL");
        // Interrupt/resume before crossing the original boundary.
        e.pause();seek(e,back-1);e.play();
        wait_until(e,[](const EngineSnapshot& s){return s.state==EngineState::ended;});
        const auto final=e.snapshot();
        check(final.position==expected-1&&final.indexed_sets==expected&&!final.play_dropped,
              "CURSOR_TEST_CROSS_FRONTIER");
        check(metric(e,"navigation_codec_opens")==streams&&metric(e,"navigation_cursor_fallbacks")==0,
              "CURSOR_TEST_CODEC_REOPEN_OR_FALLBACK");
        check(metric(e,"origin_replay_work")==origin_before,"CURSOR_TEST_ORIGIN_REPLAY");
        if(!long_gop)check(metric(e,"request_decode_work")-before<=(expected-back+30)*streams,
              "CURSOR_TEST_FRONTIER_REPLAY");
        std::cout<<e.diagnostics_json()<<'\n';e.close();
        return 0;
    }catch(const std::exception& e){std::cerr<<e.what()<<'\n';return 1;}
}
