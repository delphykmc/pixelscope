// Actual engine worker/queue path, not the standalone SW oracle.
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
    const auto at=json.find(key);check(at!=std::string::npos,"COLD_TEST_MISSING_METRIC");
    return std::stoull(json.substr(at+key.size()));
}
static void seek(NativeEngine& e,size_t n){
    e.seek(n);
    const auto start=std::chrono::steady_clock::now();
    for(;;){
        const auto s=e.snapshot();
        if(s.state==EngineState::faulted)throw std::runtime_error(s.error);
        if(s.state==EngineState::paused&&s.position==n)return;
        check(std::chrono::steady_clock::now()-start<std::chrono::seconds(30),"COLD_TEST_TIMEOUT");
        e.tick();std::this_thread::sleep_for(std::chrono::milliseconds(1));
    }
}
int wmain(int argc,wchar_t** argv){
    try{
        check(argc==2||(argc==3&&std::wstring(argv[1])==L"--hw"),"usage: probe_cold_seek_shadow_test [--hw] video");
        EngineOptions opts;opts.inputs={argv[argc-1]};opts.mode=argc==3?DecodeMode::hardware:DecodeMode::software;
        opts.progressive=true;opts.index_seconds=0;opts.cache_mib=0;
        opts.cold_seek_shadow=true;
        const auto map=probe::mp4::read_map(std::filesystem::path(opts.inputs[0]));
        size_t target=map.presentation.size()/2;
        while(target+1<map.presentation.size()&&map.presentation[target].sample==map.presentation[target].key_candidate)++target;
        check(target>1&&target+1<map.presentation.size()&&map.presentation[target].sample>map.presentation[target].key_candidate,"COLD_TEST_NO_NONKEY_TARGET");
        NativeEngine e;e.open(opts);
        check(e.snapshot().indexed_sets==1,"COLD_TEST_EXPECTED_SEED");
        seek(e,target);
        check(e.snapshot().indexed_sets==target+1&&e.snapshot().accepted==1,"COLD_TEST_INDEX_OR_ACCEPT_COUNT");
        check(metric(e,"cold_shadow_attempts")==1&&metric(e,"cold_shadow_matches")==1&&
              metric(e,"cold_shadow_fallbacks")==0&&metric(e,"cold_shadow_packets")>0,"COLD_TEST_SHADOW_MATCH");
        std::cout<<e.diagnostics_json()<<'\n';
        seek(e,target+1);seek(e,0);e.close();
        // Deterministically cancel after candidate identity but BEFORE the
        // authoritative cursor/index is touched or any result is published.
        e.open(opts);ProbeAccess::cancel_test_arm(e);e.seek(target);
        const auto cancel_start=std::chrono::steady_clock::now();
        while(!ProbeAccess::cancel_test_held(e)){
            check(std::chrono::steady_clock::now()-cancel_start<std::chrono::seconds(30),"COLD_TEST_CANCEL_TIMEOUT");
            e.tick();std::this_thread::sleep_for(std::chrono::milliseconds(1));
        }
        check(e.snapshot().indexed_sets==1&&e.snapshot().accepted==0,"COLD_TEST_CANCEL_PROVISIONAL_ROW");
        ProbeAccess::cancel_test_finish(e);
        seek(e,target);
        check(e.snapshot().accepted==1&&e.snapshot().indexed_sets==target+1&&
              metric(e,"cold_shadow_attempts")==1&&metric(e,"cold_shadow_matches")==1,"COLD_TEST_CANCEL_RECOVERY");
        e.close();
        // Force a candidate budget rejection: normal prefix path still
        // completes exactly and does not make provisional rows visible.
        opts.cold_seek_packet_cap=1;e.open(opts);seek(e,target);
        check(e.snapshot().indexed_sets==target+1&&e.snapshot().accepted==1,"COLD_TEST_FALLBACK_INDEX");
        check(metric(e,"cold_shadow_attempts")==1&&metric(e,"cold_shadow_matches")==0&&
              metric(e,"cold_shadow_fallbacks")==1,"COLD_TEST_FALLBACK");
        std::cout<<e.diagnostics_json()<<'\n';
        e.close();
        return 0;
    }catch(const std::exception& e){std::cerr<<e.what()<<'\n';return 1;}
}
