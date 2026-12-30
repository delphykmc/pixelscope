#include "native_engine.hpp"
#include "native_engine_probe_access.hpp"
#include "cold_seek_candidate.hpp"
#include <chrono>
#include <iostream>
#include <thread>

using namespace pixelscope::video;
static void check(bool v,const char* reason){if(!v)throw std::runtime_error(reason);}
static uint64_t metric(NativeEngine& e,const char* name){
    const auto json=e.diagnostics_json(),key=std::string("\"")+name+"\":";
    const auto at=json.find(key);check(at!=std::string::npos,"PREVIEW_TEST_MISSING_METRIC");
    return std::stoull(json.substr(at+key.size()));
}
template<class P>static void wait(NativeEngine& e,P done){
    const auto start=std::chrono::steady_clock::now();
    for(;;){
        const auto s=e.snapshot();
        if(s.state==EngineState::faulted)throw std::runtime_error(s.error);
        if(done(s))return;
        check(std::chrono::steady_clock::now()-start<std::chrono::seconds(30),"PREVIEW_TEST_TIMEOUT");
        e.tick();std::this_thread::sleep_for(std::chrono::milliseconds(1));
    }
}
static void seek(NativeEngine& e,size_t n,bool provisional){
    e.seek(n);wait(e,[](const EngineSnapshot& s){return s.state==EngineState::paused;});
    const auto s=e.snapshot();
    if(provisional)check(s.provisional_position==n,"PREVIEW_TEST_EXPECTED_PROVISIONAL");
    else check(s.position==n&&!s.provisional_position,"PREVIEW_TEST_EXPECTED_VERIFIED");
}
int wmain(int argc,wchar_t** argv){
    try{
        check(argc==2||(argc==3&&std::wstring(argv[1])==L"--hw"),"usage: probe_cold_seek_fast_preview_test [--hw] video");
        EngineOptions opts;opts.inputs={argv[argc-1]};opts.mode=argc==3?DecodeMode::hardware:DecodeMode::software;
        opts.progressive=true;opts.index_seconds=0;opts.cache_mib=128;opts.cold_seek_fast_preview=true;
        const auto map=probe::mp4::read_map(std::filesystem::path(opts.inputs[0]));
        size_t target=map.presentation.size()*3/4;
        while(target+1<map.presentation.size()&&map.presentation[target].sample==map.presentation[target].key_candidate)++target;
        check(target>2&&target+1<map.presentation.size()&&map.presentation[target].sample>map.presentation[target].key_candidate,"PREVIEW_TEST_TARGET");
        NativeEngine e;e.open(opts);
        check(e.snapshot().indexed_sets==1,"PREVIEW_TEST_INITIAL_SEED");
        seek(e,0,false);
        const auto work=metric(e,"request_decode_work");
        const auto cache=metric(e,"cache_peak_bytes");
        seek(e,target,true);
        auto s=e.snapshot();
        check(s.position==0&&s.indexed_sets==1&&s.accepted==1,"PREVIEW_TEST_PROVISIONAL_COMMITTED");
        check(metric(e,"request_decode_work")==work&&metric(e,"cache_peak_bytes")==cache,"PREVIEW_TEST_PREFIX_OR_CACHE_CHANGED");
        check(metric(e,"cold_preview_accepted")==1&&metric(e,"cold_preview_packets")>0&&
              metric(e,"cold_preview_packets")<target,"PREVIEW_TEST_NO_PACKET_WORK_REDUCTION");
        seek(e,target-1,true);
        check(e.snapshot().position==0&&e.snapshot().indexed_sets==1,"PREVIEW_TEST_BACKWARD_INDEX");
        // Cancel a new request after actual candidate decode but before
        // publication. Previous displayed candidate/verified state survives.
        ProbeAccess::cancel_test_arm(e);e.seek(target);
        wait(e,[&](const EngineSnapshot&){return ProbeAccess::cancel_test_held(e);});
        ProbeAccess::cancel_test_finish(e);
        s=e.snapshot();
        check(s.position==0&&s.provisional_position==target-1&&s.indexed_sets==1&&s.accepted==1&&
              metric(e,"cold_preview_accepted")==2,"PREVIEW_TEST_CANCEL_CHANGED_POSITION");
        // Play must begin from the provisional target, revalidate via the
        // contiguous decoder, and seal at genuine EOF.
        e.play();wait(e,[](const EngineSnapshot& st){return st.state==EngineState::ended;});
        s=e.snapshot();
        check(!s.provisional_position&&s.position==s.expected_sets-1&&s.indexed_sets==s.expected_sets&&
              s.play_accepted==s.expected_sets-(target-1)&&!s.play_dropped,"PREVIEW_TEST_RECONCILE_PLAY");
        std::cout<<e.diagnostics_json()<<'\n';e.close();
        // A deliberately too-small packet budget forces verified fallback.
        opts.cold_seek_packet_cap=1;e.open(opts);seek(e,target,false);
        s=e.snapshot();
        check(s.position==target&&!s.provisional_position&&s.indexed_sets==target+1&&s.accepted==1&&
              metric(e,"cold_preview_accepted")==0&&metric(e,"cold_preview_fallbacks")==1,"PREVIEW_TEST_FALLBACK");
        std::cout<<e.diagnostics_json()<<'\n';e.close();
        return 0;
    }catch(const std::exception& e){std::cerr<<e.what()<<'\n';return 1;}
}
