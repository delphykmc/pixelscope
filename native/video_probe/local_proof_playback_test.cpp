#include "native_engine.hpp"
#include "native_engine_probe_access.hpp"
#include "cold_seek_candidate.hpp"
#include <chrono>
#include <iostream>
#include <thread>
using namespace pixelscope::video;
using namespace std::chrono_literals;
static void check(bool ok,const char* why){if(!ok)throw std::runtime_error(why);}
static uint64_t metric(NativeEngine& e,const char* name){
    const auto json=e.diagnostics_json(),key=std::string("\"")+name+"\":";
    const auto at=json.find(key);check(at!=std::string::npos,"LOCAL_MISSING_METRIC");
    return std::stoull(json.substr(at+key.size()));
}
template<class F>static void wait(NativeEngine& e,F done){
    const auto start=std::chrono::steady_clock::now();
    for(;;){
        const auto s=e.snapshot();
        if(s.state==EngineState::faulted)throw std::runtime_error(s.error);
        if(done(s))return;
        check(std::chrono::steady_clock::now()-start<30s,"LOCAL_TIMEOUT");
        e.tick();std::this_thread::sleep_for(1ms);
    }
}
static void seek(NativeEngine& e,size_t n){
    e.seek(n);wait(e,[&](const EngineSnapshot& s){return s.state==EngineState::paused&&s.position==n;});
}
int wmain(int argc,wchar_t** argv){
    try{
        check(argc==2,"usage: probe_local_proof_playback_test video");
        EngineOptions opts;opts.inputs={argv[1]};opts.mode=DecodeMode::software;
        opts.progressive=true;opts.index_seconds=0;opts.cold_seek_fast_preview=true;
        opts.idle_index=true;opts.local_proof_playback=true;
        const auto map=probe::mp4::read_map(std::filesystem::path(argv[1]));
        size_t target=map.presentation.size()*3/4;
        while(target+1<map.presentation.size()&&map.presentation[target].sample==map.presentation[target].key_candidate)++target;
        check(target>2&&target+2<map.presentation.size(),"LOCAL_TARGET");
        NativeEngine e;e.open(opts);
        ProbeAccess::limit_idle_for_test(e,1);
        seek(e,target);
        auto s=e.snapshot();
        check(s.indexed_sets==1&&s.locally_verified_position&&!s.provisional_position,"LOCAL_SEEK_PREFIX");
        const auto before=metric(e,"request_decode_work");
        e.play();
        wait(e,[](const EngineSnapshot& st){return st.play_accepted>=1;});
        s=e.snapshot();
        check(s.position==target+1&&s.indexed_sets==1&&s.locally_verified_position,"LOCAL_FIRST_PLAY");
        wait(e,[](const EngineSnapshot& st){return st.state==EngineState::ended;});
        s=e.snapshot();
        check(s.position==s.expected_sets-1&&s.indexed_sets==1&&s.play_accepted==s.expected_sets-target-1&&!s.play_dropped,"LOCAL_END");
        check(metric(e,"request_decode_work")==before&&metric(e,"navigation_codec_opens")==1&&metric(e,"local_proof_continuations")>0,"LOCAL_WORK");
        // Unpark the test-only cap and start a fresh request so the worker
        // recomputes the idle target. Reconcile all actual decoded rows.
        ProbeAccess::limit_idle_for_test(e,0);
        seek(e,s.expected_sets-1);s=e.snapshot();
        const auto accepted=s.accepted,generation=s.generation;
        wait(e,[](const EngineSnapshot& st){return st.indexed_sets==st.expected_sets&&st.locally_verified_sets==0;});
        s=e.snapshot();
        check(s.position==s.expected_sets-1&&!s.locally_verified_position&&s.accepted==accepted&&s.generation==generation,"LOCAL_RECONCILE");
        check(metric(e,"idle_index_failures")==0,"LOCAL_IDLE_FAILURE");
        std::cout<<e.diagnostics_json()<<'\n';e.close();
        opts.cold_seek_packet_cap=1;e.open(opts);ProbeAccess::limit_idle_for_test(e,1);
        seek(e,target);s=e.snapshot();
        check(s.indexed_sets==target+1&&!s.locally_verified_position&&metric(e,"local_proof_fallbacks")==1,"LOCAL_PACKET_CAP_FALLBACK");
        e.close();return 0;
    }catch(const std::exception& e){std::cerr<<e.what()<<'\n';return 1;}
}
