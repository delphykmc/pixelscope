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
static void multi(int argc,wchar_t** argv){
    EngineOptions opts;opts.mode=DecodeMode::software;opts.progressive=true;opts.phone_compare=true;
    opts.idle_index=true;opts.local_proof_playback=true;
    for(int i=1;i<argc;++i)opts.inputs.emplace_back(argv[i]);
    for(int duration:{0,1}){
        opts.index_seconds=duration;
        NativeEngine e;e.open(opts);ProbeAccess::limit_idle_for_test(e,1);
        const auto count=e.snapshot().expected_sets;
        check(count>=24,"LOCAL_MULTI_COUNT");const auto target=count*3/4;
        seek(e,target);
        auto s=e.snapshot();
        check(s.indexed_sets==1&&s.locally_verified_position&&s.locally_verified_sets==1,"LOCAL_MULTI_ATOMIC_SEEK");
        seek(e,target-1);
        check(e.snapshot().locally_verified_position,"LOCAL_MULTI_BACK");
        e.play();wait(e,[](const EngineSnapshot& st){return st.play_accepted>=1;});
        s=e.snapshot();
        check(s.position==target&&s.indexed_sets==1&&s.locally_verified_position,"LOCAL_MULTI_FIRST");
        wait(e,[](const EngineSnapshot& st){return st.state==EngineState::ended;});
        s=e.snapshot();
        check(s.position==count-1&&s.play_accepted==count-target&&s.locally_verified_position&&
              s.indexed_sets==1&&metric(e,"request_decode_work")==0&&
              metric(e,"navigation_codec_opens")==opts.inputs.size(),"LOCAL_MULTI_END");
        ProbeAccess::limit_idle_for_test(e,0);seek(e,count-1);
        s=e.snapshot();const auto accepted=s.accepted,gen=s.generation;
        wait(e,[](const EngineSnapshot& st){return st.indexed_sets==st.expected_sets&&st.locally_verified_sets==0;});
        s=e.snapshot();
        check(s.position==count-1&&!s.locally_verified_position&&s.accepted==accepted&&s.generation==gen&&
              metric(e,"idle_index_failures")==0,"LOCAL_MULTI_RECONCILE");
        std::cout<<e.diagnostics_json()<<'\n';e.close();
        // Deterministically preempt after the first stream's origin decode.
        e.open(opts);ProbeAccess::limit_idle_for_test(e,1);seek(e,target);
        ProbeAccess::arm_idle_preempt(e);ProbeAccess::limit_idle_for_test(e,0);e.play();
        wait(e,[&](const EngineSnapshot& st){return st.state==EngineState::playing&&ProbeAccess::idle_preempt_held(e);});
        seek(e,target-2);
        s=e.snapshot();
        check(s.position==target-2&&s.indexed_sets>=2&&metric(e,"idle_preempted_rows")==1,"LOCAL_MULTI_MID_ROW_PREEMPT");
        wait(e,[](const EngineSnapshot& st){return st.indexed_sets==st.expected_sets&&st.locally_verified_sets==0;});
        check(metric(e,"idle_index_failures")==0,"LOCAL_MULTI_PREEMPT_RECONCILE");e.close();
    }
    // Force the local guard to reject a non-key target, then preempt the
    // exact foreground prefix extension after the first source's decode.
    opts.cold_seek_packet_cap=1;opts.index_seconds=0;
    NativeEngine e;e.open(opts);ProbeAccess::limit_idle_for_test(e,1);
    const auto count=e.snapshot().expected_sets;
    auto map=probe::mp4::read_map(std::filesystem::path(opts.inputs[0]));
    size_t target=count/2;
    while(target+1<count&&map.presentation[target].sample==map.presentation[target].key_candidate)++target;
    check(target+1<count,"LOCAL_MULTI_FALLBACK_TARGET");
    ProbeAccess::arm_idle_preempt(e);e.seek(target);
    wait(e,[&](const EngineSnapshot& st){return st.state==EngineState::seeking&&ProbeAccess::idle_preempt_held(e);});
    seek(e,0);
    check(e.snapshot().indexed_sets>=2&&e.snapshot().position==0,"LOCAL_MULTI_FOREGROUND_FALLBACK_PREEMPT");
    ProbeAccess::limit_idle_for_test(e,0);seek(e,0);
    wait(e,[](const EngineSnapshot& st){return st.indexed_sets==st.expected_sets;});
    check(metric(e,"idle_index_failures")==0,"LOCAL_MULTI_FOREGROUND_FALLBACK_REPAIR");e.close();
}
// Owner sequence on mixed HEVC edit-list/HLG and unequal CFR sources.
// Force the otherwise nondeterministic timestamp-seek failure, not the
// result: the recovery must cold-open, decode and match actual indexed PTS
// and SW luma for each lane. Then resume and seek again normally.
static void recovery(int argc,wchar_t** argv){
    EngineOptions opts;opts.mode=DecodeMode::software;opts.progressive=true;
    opts.phone_compare=true;opts.idle_index=true;opts.local_proof_playback=true;
    opts.index_seconds=0;opts.cache_mib=0;opts.cold_seek_packet_cap=1;
    for(int i=2;i<argc;++i)opts.inputs.emplace_back(argv[i]);
    check(opts.inputs.size()==4,"RECOVERY_SOURCE_COUNT");
    NativeEngine e;e.open(opts);ProbeAccess::limit_idle_for_test(e,1);
    const auto count=e.snapshot().expected_sets;
    check(count>=40,"RECOVERY_COUNT");
    const auto map=probe::mp4::read_map(std::filesystem::path(opts.inputs[0]));
    size_t far=count*3/4;
    while(far+3<count&&map.presentation[far].sample==map.presentation[far].key_candidate)++far;
    check(far+3<count,"RECOVERY_TARGET");
    e.play();wait(e,[](const EngineSnapshot& s){return s.play_accepted>=2;});
    e.pause();seek(e,far);
    check(e.snapshot().indexed_sets>far&&!e.snapshot().locally_verified_position,"RECOVERY_VERIFY_FALLBACK");
    e.play();const auto first=e.snapshot().play_accepted;
    wait(e,[&](const EngineSnapshot& s){return s.play_accepted>first;});
    e.pause();
    const auto back=count/3;
    ProbeAccess::force_origin_reopen_for_test(e,true);
    seek(e,back);
    check(metric(e,"origin_reopens")>=opts.inputs.size(),"RECOVERY_COLD_OPEN_NOT_USED");
    ProbeAccess::force_origin_reopen_for_test(e,false);
    e.play();const auto resumed=e.snapshot().play_accepted;
    wait(e,[&](const EngineSnapshot& s){return s.play_accepted>resumed;});
    check(e.snapshot().position==back+1,"RECOVERY_RESUME_POSITION");
    e.pause();seek(e,back-2);seek(e,far+1);
    check(e.snapshot().position==far+1&&metric(e,"stale_results")==0,"RECOVERY_REPEAT_SEEK");
    e.play();wait(e,[](const EngineSnapshot& s){return s.state==EngineState::ended;});
    check(e.snapshot().position==count-1&&e.snapshot().indexed_sets==count,"RECOVERY_EOF");
    std::cout<<e.diagnostics_json()<<'\n';e.close();

    // Resource-limited owner: deny every extra decoder. A far seek extends
    // the real prefix, a backward seek must preserve the real origin and
    // seal the remaining rows before touching any primary cursor.
    e.open(opts);ProbeAccess::limit_idle_for_test(e,1);
    ProbeAccess::deny_navigation_for_test(e,true);
    seek(e,far);
    check(e.snapshot().indexed_sets==far+1,"RECOVERY_NO_SPARE_PREFIX");
    seek(e,back);
    check(e.snapshot().indexed_sets==count&&metric(e,"origin_seals")==1&&
          metric(e,"navigation_codec_opens")==0,"RECOVERY_NO_SPARE_SEAL");
    // Inject a missing indexed predecessor on a genuine cold decode.
    // Exact target PTS/luma must succeed across all lanes, without claiming
    // new origin proof. The index must not be altered.
    ProbeAccess::force_origin_reopen_for_test(e,true);
    ProbeAccess::skip_indexed_for_test(e,true);
    seek(e,far);
    check(e.snapshot().position==far&&e.snapshot().indexed_sets==count&&
          metric(e,"indexed_gap_reads")>=opts.inputs.size(),"RECOVERY_EXACT_GAP");
    ProbeAccess::force_origin_reopen_for_test(e,false);
    ProbeAccess::skip_indexed_for_test(e,false);
    e.play();wait(e,[](const EngineSnapshot& st){return st.state==EngineState::ended;});
    check(e.snapshot().position==count-1&&e.snapshot().indexed_sets==count,"RECOVERY_NO_SPARE_EOF");
    std::cout<<e.diagnostics_json()<<'\n';e.close();

    // Strict origin extension remains distinct. A single source intentionally
    // has no seal policy; force an origin repair after a backward exact read,
    // omit one already indexed frame, and prove no new row can be published.
    opts.inputs.resize(1);opts.phone_compare=false;
    e.open(opts);ProbeAccess::limit_idle_for_test(e,1);
    ProbeAccess::deny_navigation_for_test(e,true);
    seek(e,far);check(e.snapshot().indexed_sets==far+1,"RECOVERY_STRICT_PREFIX");
    seek(e,back);
    ProbeAccess::force_origin_reopen_for_test(e,true);
    ProbeAccess::skip_indexed_for_test(e,true);
    bool rejected=false;
    try{seek(e,far+1);}catch(const std::runtime_error& err){
        rejected=std::string(err.what()).find("NAV_INDEX_ORIGIN_DISCONTINUITY")!=std::string::npos;
    }
    check(rejected&&e.snapshot().indexed_sets==far+1&&e.snapshot().state==EngineState::faulted,
          "RECOVERY_STRICT_GAP_MUST_NOT_APPEND");
    e.close();

    // With Fast Seek disabled, an injected missing decoder output must
    // fail the independent sample-PTS oracle BEFORE the append commits.
    opts.local_proof_playback=false;opts.idle_index=false;
    e.open(opts);seek(e,back);
    const auto prefix=e.snapshot().indexed_sets;
    ProbeAccess::skip_append_for_test(e,true);
    rejected=false;
    try{seek(e,prefix);}catch(const std::runtime_error& err){
        rejected=std::string(err.what()).find("NAV_INDEX_SAMPLE_PTS_MISMATCH")!=std::string::npos;
    }
    check(rejected&&e.snapshot().indexed_sets==prefix&&e.snapshot().state==EngineState::faulted,
          "RECOVERY_APPEND_GAP_MUST_NOT_COMMIT");
    e.close();

    // Idle verification must report the original mismatch, even with no
    // sparse local proof. Cover a skipped output, early EOF, and extra tail.
    opts.idle_index=true;
    for(unsigned mode=0;mode<3;++mode){
        e.open(opts);
        // Arm before the foreground seek; the injection applies ONLY to idle
        // indexing. Do not release a test limit after the worker has parked
        // with a captured empty idle_target: that cannot schedule a new row.
        if(mode==0)ProbeAccess::skip_append_for_test(e,true,true);
        else ProbeAccess::append_eof_for_test(e,mode,true);
        const auto target=mode==2?e.snapshot().expected_sets-2:back;
        seek(e,target);
        const auto committed=target+1;
        check(e.snapshot().indexed_sets==committed,"RECOVERY_IDLE_ORACLE_PREFIX");
        rejected=false;
        try{wait(e,[](const EngineSnapshot&){return false;});}
        catch(const std::runtime_error& err){
            rejected=std::string(err.what()).find(mode==0?"NAV_INDEX_SAMPLE_PTS_MISMATCH":
                "FULL_CLIP_FRAME_COUNT_MISMATCH")!=std::string::npos;
            if(!rejected)std::cerr<<"idle injection mode="<<mode<<" error="<<err.what()<<'\n';
        }
        if(!rejected||e.snapshot().indexed_sets!=committed||e.snapshot().state!=EngineState::faulted)
            std::cerr<<"idle injection mode="<<mode<<" expected prefix="<<committed
                     <<" observed prefix="<<e.snapshot().indexed_sets<<" state="<<static_cast<int>(e.snapshot().state)<<'\n';
        check(rejected&&e.snapshot().indexed_sets==committed&&e.snapshot().state==EngineState::faulted,
              "RECOVERY_IDLE_ORACLE_FAULT_MUST_SURFACE");
        e.close();
    }
}
int wmain(int argc,wchar_t** argv){
    try{
        if(argc==6&&std::wstring(argv[1])==L"--recovery"){recovery(argc,argv);return 0;}
        check(argc>=2&&argc<=5,"usage: probe_local_proof_playback_test video [video ...]");
        if(argc>2){multi(argc,argv);return 0;}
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
        // Allow actual cooperative origin rows while local PLAY is active.
        // No owner-side index command, no new generation, no prefix wait.
        e.open(opts);ProbeAccess::limit_idle_for_test(e,1);seek(e,target);
        check(e.snapshot().locally_verified_position,"LOCAL_INTERLEAVE_SEEK");
        ProbeAccess::limit_idle_for_test(e,0);e.play();
        const auto playback_generation=e.snapshot().generation;
        wait(e,[&](const EngineSnapshot& st){return st.play_accepted>=1&&st.indexed_sets>1&&metric(e,"idle_play_rows")>0;});
        s=e.snapshot();
        check(s.state==EngineState::playing&&s.generation==playback_generation&&s.indexed_sets<target&&
              s.locally_verified_position&&metric(e,"idle_play_rows")>0,"LOCAL_INTERLEAVE_ACTIVE");
        wait(e,[](const EngineSnapshot& st){return st.state==EngineState::ended;});
        s=e.snapshot();
        check(s.position==s.expected_sets-1&&s.play_accepted==s.expected_sets-target-1&&
              s.generation==playback_generation&&!s.play_dropped&&metric(e,"request_decode_work")==0&&
              metric(e,"navigation_codec_opens")==1,"LOCAL_INTERLEAVE_END");
        const auto interleaved_accepted=s.accepted;
        wait(e,[](const EngineSnapshot& st){return st.indexed_sets==st.expected_sets&&st.locally_verified_sets==0;});
        s=e.snapshot();
        check(s.accepted==interleaved_accepted&&s.generation==playback_generation&&
              metric(e,"idle_index_failures")==0,"LOCAL_INTERLEAVE_RECONCILE");
        std::cout<<e.diagnostics_json()<<'\n';e.close();
        // Park a spare origin row after actual decode, then replace the
        // generation with a new local seek. Keep the committed row and never
        // publish a frame from the preempted generation.
        e.open(opts);ProbeAccess::limit_idle_for_test(e,1);seek(e,target);
        ProbeAccess::arm_idle_preempt(e);ProbeAccess::limit_idle_for_test(e,0);e.play();
        wait(e,[&](const EngineSnapshot& st){return st.state==EngineState::playing&&ProbeAccess::idle_preempt_held(e);});
        const auto old=e.snapshot().generation;
        seek(e,target-2);
        s=e.snapshot();
        check(s.generation!=old&&s.position==target-2&&s.indexed_sets>=2&&
              metric(e,"idle_preempted_rows")==1&&metric(e,"stale_results")==0,"LOCAL_INTERLEAVE_PREEMPT");
        e.close();
        opts.cold_seek_packet_cap=1;e.open(opts);ProbeAccess::limit_idle_for_test(e,1);
        seek(e,target);s=e.snapshot();
        check(s.indexed_sets==target+1&&!s.locally_verified_position&&metric(e,"local_proof_fallbacks")==1,"LOCAL_PACKET_CAP_FALLBACK");
        e.close();return 0;
    }catch(const std::exception& e){std::cerr<<e.what()<<'\n';return 1;}
}
