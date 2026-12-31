#pragma once
#include "native_engine.hpp"
namespace pixelscope::video {
// Probe-only hooks. Not a product API/ABI contract; the regular public API
// has no way to park a decoder or override the playback range.
struct ProbeAccess {
#ifdef PIXELSCOPE_RECOVERY_TEST_HOOKS
    static void append_eof_for_test(NativeEngine&,unsigned mode,bool idle_only=false);
    static void skip_append_for_test(NativeEngine&,bool enabled,bool idle_only=false);
    static void deny_navigation_for_test(NativeEngine&,bool enabled);
    static void skip_indexed_for_test(NativeEngine&,bool enabled);
    static void force_origin_reopen_for_test(NativeEngine&,bool enabled);
#endif
    static void arm_idle_preempt(NativeEngine&);
    static bool idle_preempt_held(const NativeEngine&);
    static void limit_idle_for_test(NativeEngine&,std::size_t limit);
    static void configure(NativeEngine&,bool interactive,bool playback);
    static void cancel_test_arm(NativeEngine&);
    static bool cancel_test_held(const NativeEngine&);
    static void cancel_test_finish(NativeEngine&);
    static void play_range(NativeEngine&,std::size_t first,std::size_t last);
    static void reset_play_metrics(NativeEngine&);
    static void mark_resume(NativeEngine&,bool);
    static void evaluate_playback(NativeEngine&);
    static void mark_lifecycle(NativeEngine&,unsigned cycles,unsigned rejected,bool recovered,bool close_inflight,double stop_ms,double close_ms);
    static void complete(NativeEngine&);
    static void record_error(NativeEngine&,const std::string&);
};
}
