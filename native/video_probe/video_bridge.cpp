#if defined(_MSC_VER) && defined(_DLL)
#error "Native video engine and bridge require the static MSVC CRT (/MT or /MTd)"
#endif
#include "video_bridge.h"
#include "bridge_mailbox.hpp"
#include "native_engine.hpp"
#include <windows.h>
#include <chrono>
#include <algorithm>
#include <stdexcept>
#include <mutex>
#include <thread>
#include <type_traits>

using namespace pixelscope::video;
static_assert(sizeof(void*)==8&&sizeof(wchar_t)==2,"Windows x64 UTF-16 ABI");
static_assert(std::is_standard_layout<pv_open_options>::value&&sizeof(pv_open_options)==72);
static_assert(std::is_standard_layout<pv_completion>::value&&sizeof(pv_completion)==152);
static_assert(std::is_standard_layout<pv_status>::value&&sizeof(pv_status)==288);

namespace {
struct Command{
    uint64_t id=0,ordinal=0;
    uint32_t kind=0;
    EngineOptions open;
    uintptr_t hwnd=0;
};
static_assert(std::is_nothrow_move_assignable<Command>::value);
template<size_t N>void error_text(char (&out)[N],const char* text)noexcept{
    for(size_t i=0;i<N;++i)out[i]=0;
    if(text)for(size_t i=0;i+1<N&&text[i];++i){const auto c=static_cast<unsigned char>(text[i]);out[i]=c>=32&&c<127?static_cast<char>(c):'?';}
}
template<class T>pv_result validate(const T* value){
    if(!value)return PV_INVALID_ARGUMENT;
    if(value->struct_size!=sizeof(T)||value->abi_version!=PV_ABI_VERSION)return PV_ABI_MISMATCH;
    return PV_OK;
}
uint32_t translate(EngineState state){
    switch(state){
    case EngineState::closed:return PV_STATE_CLOSED;
    case EngineState::ready:return PV_STATE_READY;
    case EngineState::seeking:return PV_STATE_SEEKING;
    case EngineState::playing:return PV_STATE_PLAYING;
    case EngineState::paused:return PV_STATE_PAUSED;
    case EngineState::ended:return PV_STATE_ENDED;
    case EngineState::faulted:return PV_STATE_FAULTED;
    }
    return PV_STATE_FAULTED;
}
bool active(EngineState state){return state==EngineState::seeking||state==EngineState::playing;}
class Wake{
    HANDLE event_=nullptr,timer_=nullptr;
public:
    Wake(){
        event_=CreateEventW(nullptr,FALSE,FALSE,nullptr);
        if(!event_)throw std::runtime_error("BRIDGE_EVENT_CREATE");
        timer_=CreateWaitableTimerExW(nullptr,nullptr,CREATE_WAITABLE_TIMER_HIGH_RESOLUTION,TIMER_MODIFY_STATE|SYNCHRONIZE);
        if(!timer_)timer_=CreateWaitableTimerExW(nullptr,nullptr,0,TIMER_MODIFY_STATE|SYNCHRONIZE);
        if(!timer_){CloseHandle(event_);event_=nullptr;throw std::runtime_error("BRIDGE_TIMER_CREATE");}
    }
    ~Wake(){if(timer_)CloseHandle(timer_);if(event_)CloseHandle(event_);}
    void notify()noexcept{SetEvent(event_);}
    void wait(double seconds){
        if(seconds<0){
            if(WaitForSingleObject(event_,INFINITE)!=WAIT_OBJECT_0)throw std::runtime_error("BRIDGE_EVENT_WAIT");
            return;
        }
        if(seconds==0)return;
        LARGE_INTEGER due{};due.QuadPart=-static_cast<LONGLONG>(std::max(1.0,seconds*10000000.0));
        if(!SetWaitableTimer(timer_,&due,0,nullptr,nullptr,FALSE))throw std::runtime_error("BRIDGE_TIMER_ARM");
        HANDLE handles[]={event_,timer_};
        const auto result=WaitForMultipleObjects(2,handles,FALSE,INFINITE);
        if(result!=WAIT_OBJECT_0&&result!=WAIT_OBJECT_0+1)throw std::runtime_error("BRIDGE_TIMER_WAIT");
    }
};
}
struct pv_session{
    std::mutex mutex;
    Wake wake;
    BridgeMailbox<Command> queue;
    pv_status status{};
    uint64_t expected_sets=0,container_sets=0;
    uint64_t indexed_gap_reads=0,origin_reopens=0,origin_seals=0;
    uint32_t has_preview=0,has_local=0;uint64_t preview_ordinal=0,local_sets=0;
    unsigned aligned_count=0;
    std::array<uint64_t,4> aligned_start{};
    std::array<double,4> aligned_seed_seconds{};
    std::atomic<bool> cancel_open{false};
    bool stopped=false;
    std::thread owner;
    pv_session(){
        status.struct_size=sizeof(status);status.abi_version=PV_ABI_VERSION;status.state=PV_STATE_CLOSED;
        owner=std::thread([this]{run();});
    }
    void sync_queue(){
        status.pending_commands=static_cast<uint32_t>(queue.pending());
        status.pending_completions=static_cast<uint32_t>(queue.completions());
        status.outstanding_commands=static_cast<uint32_t>(queue.outstanding());
        status.active_request_id=queue.active();status.last_completed_id=queue.last_completed();
    }
    void publish(const EngineSnapshot& s){ // mutex held
        if(queue.closing())return;
        status.state=translate(s.state);status.renderer_attached=s.renderer_attached?1u:0u;
        status.has_position=s.position.has_value()?1u:0u;status.position=s.position.value_or(0);
        has_preview=s.provisional_position.has_value()?1u:0u;preview_ordinal=s.provisional_position.value_or(0);
        has_local=s.locally_verified_position?1u:0u;local_sets=s.locally_verified_sets;
        status.has_target=s.target.has_value()?1u:0u;status.target=s.target.value_or(0);
        status.width=s.width;status.height=s.height;status.fps=s.fps;status.indexed_sets=s.indexed_sets;expected_sets=s.expected_sets;container_sets=s.container_sets;
        aligned_count=s.aligned_count;aligned_start=s.aligned_start;aligned_seed_seconds=s.aligned_seed_seconds;
        indexed_gap_reads=s.indexed_gap_reads;origin_reopens=s.origin_reopens;origin_seals=s.origin_seals;
        status.generation=s.generation;status.accepted=s.accepted;status.play_sets=s.play_sets;status.play_accepted=s.play_accepted;
        status.play_presented=s.play_presented;status.play_dropped=s.play_dropped;status.queue_peak_sets=s.queue_peak_sets;status.play_wall_s=s.play_wall_s;
        error_text(status.error,s.error.c_str());
    }
    pv_result enqueue(Command command,uint64_t* id){
        if(!id)return PV_INVALID_ARGUMENT;
        std::lock_guard<std::mutex> lock(mutex);
        const auto result=queue.submit(std::move(command),*id);sync_queue();
        if(result==PV_OK)wake.notify();return result;
    }
    void dispatch(NativeEngine& engine,Command& c){
        switch(c.kind){
        case PV_CMD_OPEN:{
            if(engine.snapshot().state!=EngineState::closed)throw std::logic_error("ENGINE_ALREADY_OPEN");
            if(c.open.mode==DecodeMode::render&&!IsWindow(reinterpret_cast<HWND>(c.hwnd)))throw std::invalid_argument("BRIDGE_INVALID_HWND");
            c.open.open_cancel=&cancel_open;
            // Only the host-rendered progressive Viewer opts into idle warmup.
            // SW/HW throughput probes retain their exact original semantics.
            c.open.idle_index=c.open.progressive&&(c.open.mode==DecodeMode::render||c.open.local_proof_playback);
            open_checkpoint(&cancel_open);
            engine.open(c.open);
            open_checkpoint(&cancel_open);
            if(c.open.mode==DecodeMode::render){
                try{engine.attach_renderer(reinterpret_cast<void*>(c.hwnd));}
                catch(...){try{engine.close();}catch(...){}throw;}
            }
            open_checkpoint(&cancel_open);
            break;}
        case PV_CMD_PLAY:engine.play();break;
        case PV_CMD_PAUSE:engine.pause();break;
        case PV_CMD_SEEK:engine.seek(static_cast<size_t>(c.ordinal));break;
        case PV_CMD_STOP:engine.stop();break;
        case PV_CMD_CLOSE:engine.close();break;
        default:throw std::invalid_argument("BRIDGE_UNKNOWN_COMMAND");
        }
    }
    void loop(NativeEngine& engine){
        for(;;){
            std::optional<Command> command;
            {
                std::lock_guard<std::mutex> lock(mutex);
                if(queue.closing())break;
                command=queue.take();sync_queue();
                if(command&&command->kind==PV_CMD_OPEN&&status.state==PV_STATE_CLOSED)status.state=PV_STATE_OPENING;
                if(command&&command->kind==PV_CMD_CLOSE){status.state=PV_STATE_CLOSING;has_preview=0;preview_ordinal=0;has_local=0;local_sets=0;}
            }
            if(command){
                uint32_t outcome=PV_DONE_OK;char reason[PV_ERROR_CAPACITY]{};
                try{dispatch(engine,*command);}
                catch(const OpenCancelled& e){outcome=PV_DONE_CANCELLED;error_text(reason,e.what());}
                catch(const std::logic_error& e){outcome=PV_DONE_REJECTED;error_text(reason,e.what());}
                catch(const std::exception& e){outcome=PV_DONE_FAILED;error_text(reason,e.what());}
                catch(...){outcome=PV_DONE_FAILED;error_text(reason,"BRIDGE_UNKNOWN_DISPATCH_ERROR");}
                const auto s=engine.snapshot();
                std::lock_guard<std::mutex> lock(mutex);
                queue.complete(outcome,reason);sync_queue();publish(s);
                if(queue.closing())break;
            }
            double delay=-1;
            const auto current=engine.snapshot();
            if(active(current.state)){
                try{delay=engine.tick();}
                catch(const std::exception&){delay=-1;} // engine enters Faulted
                const auto s=engine.snapshot();
                std::lock_guard<std::mutex> lock(mutex);publish(s);
            }else if(current.state==EngineState::paused||current.state==EngineState::ended){
                // Local evidence may be reconciled (or fault) while idle/ended.
                try{engine.tick();}catch(const std::exception&){}
                const auto updated=engine.snapshot();
                std::lock_guard<std::mutex> lock(mutex);publish(updated);
                if(updated.idle_index_pending)delay=.1;
            }
            {
                std::lock_guard<std::mutex> lock(mutex);
                if(queue.closing())break;
                if(queue.pending())continue;
            }
            wake.wait(delay);
        }
        engine.close();
    }
    void run()noexcept{
        char terminal[PV_ERROR_CAPACITY]{};
        try{
            NativeEngine engine;loop(engine);
        }catch(const std::exception& e){error_text(terminal,e.what());}
        catch(...){error_text(terminal,"BRIDGE_OWNER_UNEXPECTED");}
        // Engine destructor has physically completed before STOPPED is visible.
        std::lock_guard<std::mutex> lock(mutex);
        if(queue.active())queue.complete(PV_DONE_FAILED,"BRIDGE_OWNER_UNEXPECTED");
        queue.shutdown();
        status.state=PV_STATE_STOPPED;status.renderer_attached=0;status.has_position=status.has_target=0;
        status.position=status.target=0;has_preview=0;preview_ordinal=0;has_local=0;local_sets=0;status.indexed_sets=0;expected_sets=0;container_sets=0;status.width=status.height=0;status.fps=0;
        error_text(status.error,terminal);stopped=true;sync_queue();
    }
};

extern "C" uint32_t PV_CALL pv_abi_version(void){return PV_ABI_VERSION;}
extern "C" pv_result PV_CALL pv_create(pv_session** out){
    if(!out)return PV_INVALID_ARGUMENT;*out=nullptr;
    try{*out=new pv_session;return PV_OK;}catch(...){return PV_INTERNAL;}
}
static pv_result submit_open(pv_session* s,const pv_open_options* options,uint64_t* id,bool progressive,
                             const int32_t* offsets=nullptr,uint32_t count=0,bool fast_preview=false,bool phone_compare=false,bool local_proof=false){
    if(!s||!id)return PV_INVALID_ARGUMENT;*id=0;const auto valid=validate(options);if(valid!=PV_OK)return valid;
    if(options->reserved||options->mode>PV_MODE_RENDER||options->stream_count<1||options->stream_count>PV_MAX_STREAMS||
       (options->index_seconds==0&&(!progressive||(!phone_compare&&options->stream_count!=1)))||options->index_seconds>600||options->cache_mib>128||options->preview>1||
       (options->mode==PV_MODE_RENDER&&!options->hwnd))return PV_INVALID_ARGUMENT;
    if(phone_compare&&(!progressive||offsets||fast_preview||options->stream_count<2))return PV_INVALID_ARGUMENT;
    if(local_proof&&(!progressive||offsets||fast_preview||(!phone_compare&&(options->stream_count!=1||options->index_seconds!=0))))return PV_INVALID_ARGUMENT;
    if(offsets&&(!progressive||count!=options->stream_count||count<2||!options->index_seconds))return PV_INVALID_ARGUMENT;
    if(fast_preview&&(!progressive||offsets||options->stream_count!=1||options->index_seconds!=0))return PV_INVALID_ARGUMENT;
    try{
        Command c;c.kind=PV_CMD_OPEN;c.hwnd=options->hwnd;c.open.progressive=progressive;c.open.phone_compare=phone_compare;c.open.cold_seek_fast_preview=fast_preview;c.open.local_proof_playback=local_proof;
        if(offsets)c.open.frame_offsets.assign(offsets,offsets+count);
        c.open.mode=options->mode==PV_MODE_SW?DecodeMode::software:options->mode==PV_MODE_HW?DecodeMode::hardware:DecodeMode::render;
        c.open.index_seconds=static_cast<int>(options->index_seconds);c.open.cache_mib=options->cache_mib;c.open.preview=options->preview!=0;
        for(uint32_t i=0;i<options->stream_count;++i){
            auto p=options->paths[i];if(!p)return PV_INVALID_ARGUMENT;
            size_t length=0;while(length<32768&&p[length])++length;
            if(!length||length==32768)return PV_INVALID_ARGUMENT;
            c.open.inputs.emplace_back(p,length);
        }
        return s->enqueue(std::move(c),id);
    }catch(...){return PV_INTERNAL;}
}
extern "C" pv_result PV_CALL pv_submit_open(pv_session* s,const pv_open_options* options,uint64_t* id){
    return submit_open(s,options,id,false);
}
extern "C" pv_result PV_CALL pv_submit_open_progressive(pv_session* s,const pv_open_options* options,uint64_t* id){
    return submit_open(s,options,id,true);
}
extern "C" pv_result PV_CALL pv_submit_open_phone_compare(pv_session* s,const pv_open_options* options,uint64_t* id){
    return submit_open(s,options,id,true,nullptr,0,false,true);
}
extern "C" pv_result PV_CALL pv_submit_open_local_proof(pv_session* s,const pv_open_options* options,uint64_t* id){
    if(!options){if(id)*id=0;return PV_INVALID_ARGUMENT;}
    // Only read stream_count after checking the versioned options layout.
    const auto valid=validate(options);if(valid!=PV_OK){if(id)*id=0;return valid;}
    return submit_open(s,options,id,true,nullptr,0,false,options->stream_count>1,true);
}
extern "C" pv_result PV_CALL pv_submit_open_fast_preview(pv_session* s,const pv_open_options* options,uint64_t* id){
    return submit_open(s,options,id,true,nullptr,0,true);
}
extern "C" pv_result PV_CALL pv_submit_open_aligned(pv_session* s,const pv_open_options* options,const int32_t* offsets,uint32_t count,uint64_t* id){
    if(!offsets){if(id)*id=0;return PV_INVALID_ARGUMENT;}
    return submit_open(s,options,id,true,offsets,count);
}
extern "C" pv_result PV_CALL pv_get_alignment_seed(pv_session* s,uint32_t stream,uint64_t* ordinal,double* pts_seconds){
    if(!s||!ordinal||!pts_seconds)return PV_INVALID_ARGUMENT;
    try{
        std::lock_guard<std::mutex> lock(s->mutex);
        if(stream>=s->aligned_count||s->status.state<PV_STATE_READY||s->status.state>PV_STATE_ENDED)return PV_NOT_READY;
        *ordinal=s->aligned_start[stream];*pts_seconds=s->aligned_seed_seconds[stream];
        return PV_OK;
    }catch(...){return PV_INTERNAL;}
}
extern "C" pv_result PV_CALL pv_get_expected_sets(pv_session* s,uint64_t* out){
    if(!s||!out)return PV_INVALID_ARGUMENT;
    try{std::lock_guard<std::mutex> lock(s->mutex);*out=s->expected_sets;return PV_OK;}catch(...){return PV_INTERNAL;}
}
extern "C" pv_result PV_CALL pv_get_container_sets(pv_session* s,uint64_t* out){
    if(!s||!out)return PV_INVALID_ARGUMENT;
    try{std::lock_guard<std::mutex> lock(s->mutex);*out=s->container_sets;return PV_OK;}catch(...){return PV_INTERNAL;}
}
extern "C" pv_result PV_CALL pv_submit(pv_session* s,uint32_t command,uint64_t ordinal,uint64_t* id){
    if(!s||!id)return PV_INVALID_ARGUMENT;*id=0;
    if(command<PV_CMD_PLAY||command>PV_CMD_CLOSE||(command!=PV_CMD_SEEK&&ordinal))return PV_INVALID_ARGUMENT;
    try{Command c;c.kind=command;c.ordinal=ordinal;return s->enqueue(std::move(c),id);}catch(...){return PV_INTERNAL;}
}
extern "C" pv_result PV_CALL pv_get_status(pv_session* s,pv_status* out){
    if(!s)return PV_INVALID_ARGUMENT;const auto valid=validate(out);if(valid!=PV_OK)return valid;
    try{std::lock_guard<std::mutex> lock(s->mutex);*out=s->status;return PV_OK;}catch(...){return PV_INTERNAL;}
}
extern "C" pv_result PV_CALL pv_get_status_with_preview(pv_session* s,pv_status* out,uint32_t* has_preview,uint64_t* ordinal){
    if(!s||!has_preview||!ordinal)return PV_INVALID_ARGUMENT;
    const auto valid=validate(out);if(valid!=PV_OK)return valid;
    try{
        std::lock_guard<std::mutex> lock(s->mutex);
        *out=s->status;*has_preview=s->has_preview;*ordinal=s->preview_ordinal;
        return PV_OK;
    }catch(...){return PV_INTERNAL;}
}
extern "C" pv_result PV_CALL pv_get_status_with_local_proof(pv_session* s,pv_status* out,uint32_t* has_local,uint64_t* local_sets){
    if(!s||!has_local||!local_sets)return PV_INVALID_ARGUMENT;
    const auto valid=validate(out);if(valid!=PV_OK)return valid;
    try{
        std::lock_guard<std::mutex> lock(s->mutex);
        *out=s->status;*has_local=s->has_local;*local_sets=s->local_sets;
        return PV_OK;
    }catch(...){return PV_INTERNAL;}
}
extern "C" pv_result PV_CALL pv_get_recovery_counts(pv_session* s,uint64_t* gap,uint64_t* reopen,uint64_t* seal){
    if(!s||!gap||!reopen||!seal)return PV_INVALID_ARGUMENT;
    try{std::lock_guard<std::mutex> lock(s->mutex);
        *gap=s->indexed_gap_reads;*reopen=s->origin_reopens;*seal=s->origin_seals;return PV_OK;
    }catch(...){return PV_INTERNAL;}
}
extern "C" pv_result PV_CALL pv_poll_completion(pv_session* s,pv_completion* out){
    if(!s)return PV_INVALID_ARGUMENT;const auto valid=validate(out);if(valid!=PV_OK)return valid;
    try{std::lock_guard<std::mutex> lock(s->mutex);if(!s->queue.poll(*out))return PV_EMPTY;s->sync_queue();return PV_OK;}catch(...){return PV_INTERNAL;}
}
extern "C" pv_result PV_CALL pv_request_shutdown(pv_session* s){
    if(!s)return PV_INVALID_ARGUMENT;
    try{
        std::lock_guard<std::mutex> lock(s->mutex);
        if(s->stopped||s->queue.closing())return PV_OK;
        s->cancel_open.store(true,std::memory_order_release);
        s->queue.shutdown();s->status.state=PV_STATE_SHUTTING_DOWN;s->status.has_target=0;s->status.target=0;s->has_preview=0;s->preview_ordinal=0;s->has_local=0;s->local_sets=0;
        s->sync_queue();s->wake.notify();return PV_OK;
    }catch(...){return PV_INTERNAL;}
}
extern "C" pv_result PV_CALL pv_destroy(pv_session* s){
    if(!s)return PV_INVALID_ARGUMENT;
    try{
        {std::lock_guard<std::mutex> lock(s->mutex);if(!s->stopped)return PV_BUSY;}
        if(s->owner.joinable())s->owner.join();
        delete s;return PV_OK;
    }catch(...){return PV_INTERNAL;}
}
