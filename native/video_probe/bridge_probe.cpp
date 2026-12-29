#include "video_bridge.h"
#include <windows.h>
#include <algorithm>
#include <chrono>
#include <cmath>
#include <iomanip>
#include <iostream>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

using Clock=std::chrono::steady_clock;
static double elapsed(Clock::time_point t){return std::chrono::duration<double>(Clock::now()-t).count();}
static void require(bool test,const char* message){if(!test)throw std::runtime_error(message);}
static void ok(pv_result result,const char* text){require(result==PV_OK,text);}
struct Window{
    HWND handle=nullptr;bool closed=false;
    static LRESULT CALLBACK proc(HWND hwnd,UINT msg,WPARAM w,LPARAM l){
        if(msg==WM_NCCREATE){auto* cs=reinterpret_cast<CREATESTRUCTW*>(l);SetWindowLongPtrW(hwnd,GWLP_USERDATA,reinterpret_cast<LONG_PTR>(cs->lpCreateParams));}
        auto* self=reinterpret_cast<Window*>(GetWindowLongPtrW(hwnd,GWLP_USERDATA));
        if(self&&(msg==WM_CLOSE||(msg==WM_KEYDOWN&&w==VK_ESCAPE))){self->closed=true;return 0;}
        return DefWindowProcW(hwnd,msg,w,l);
    }
    Window(){
        WNDCLASSW cls{};cls.lpfnWndProc=proc;cls.hInstance=GetModuleHandleW(nullptr);cls.lpszClassName=L"PixelScopeBridgeProbe";
        require(RegisterClassW(&cls)!=0,"BRIDGE_WINDOW_CLASS");
        handle=CreateWindowExW(0,cls.lpszClassName,L"PixelScope C ABI host probe",WS_OVERLAPPEDWINDOW,
            CW_USEDEFAULT,CW_USEDEFAULT,1280,720,nullptr,nullptr,cls.hInstance,this);
        require(handle!=nullptr,"BRIDGE_WINDOW_CREATE");ShowWindow(handle,SW_SHOW);
    }
    ~Window(){if(handle)DestroyWindow(handle);}
};
static void pump(Window* window,bool strict=true){
    MSG msg{};while(PeekMessageW(&msg,nullptr,0,0,PM_REMOVE)){TranslateMessage(&msg);DispatchMessageW(&msg);}
    if(strict&&window)require(!window->closed,"BRIDGE_WINDOW_CLOSED");
}
template<class T>T abi(){T t{};t.struct_size=sizeof(t);t.abi_version=PV_ABI_VERSION;return t;}
struct Report{
    std::string mode="unknown",error;
    unsigned streams=0,seconds=0;
    bool preview=false,completed=false,abi_verified=false,reopen_verified=false,shutdown_verified=false,copy_verified=false,target=false;
    uint64_t submitted=0,completions=0,play_sets=0,play_accepted=0,play_presented=0,play_dropped=0,queue_peak=0;
    double submit_max_ms=0,open_ms=0,close_ms=0,shutdown_ms=0,play_wall=0,fps=0;
    static void str(const std::string& s){std::cout<<'"';for(unsigned char c:s){if(c=='"'||c=='\\')std::cout<<'\\';std::cout<<(c>=32&&c<127?static_cast<char>(c):'?');}std::cout<<'"';}
    void emit()const{
        std::cout<<std::boolalpha<<std::fixed<<std::setprecision(4)<<"{\"schema\":1,\"mode\":";str(mode);
        std::cout<<",\"stream_count\":"<<streams<<",\"seconds\":"<<seconds<<",\"preview\":"<<preview
            <<",\"completed\":"<<completed<<",\"abi_verified\":"<<abi_verified<<",\"open_copy_verified\":"<<copy_verified
            <<",\"reopen_verified\":"<<reopen_verified<<",\"shutdown_verified\":"<<shutdown_verified
            <<",\"submitted\":"<<submitted<<",\"completions\":"<<completions<<",\"submit_max_ms\":"<<submit_max_ms
            <<",\"open_ms\":"<<open_ms<<",\"close_ms\":"<<close_ms<<",\"shutdown_ms\":"<<shutdown_ms
            <<",\"play_sets\":"<<play_sets<<",\"play_accepted\":"<<play_accepted<<",\"play_presented\":"<<play_presented
            <<",\"play_dropped\":"<<play_dropped<<",\"play_wall_s\":"<<play_wall<<",\"play_present_fps\":"<<fps
            <<",\"queue_peak_sets\":"<<queue_peak<<",\"playback_target_met\":"<<target<<",\"rejected_reasons\":[";
        if(!error.empty())str(error);std::cout<<"]}\n";
    }
};
struct Session{
    pv_session* handle=nullptr;
    Window* window;Report& report;
    explicit Session(Window* w,Report& r):window(w),report(r){ok(pv_create(&handle),"BRIDGE_CREATE");}
    ~Session(){
        if(!handle)return;
        pv_request_shutdown(handle);
        // Keep the borrowed HWND alive through cooperative shutdown, even
        // after a failed test. The external runner can terminate the process.
        while(true){
            pump(window,false);auto s=abi<pv_status>();
            if(pv_get_status(handle,&s)==PV_OK&&s.state==PV_STATE_STOPPED){pv_destroy(handle);return;}
            Sleep(1);
        }
    }
    pv_status status(){auto s=abi<pv_status>();ok(pv_get_status(handle,&s),"BRIDGE_STATUS");return s;}
    template<class F>pv_status wait(F done,double timeout=30){
        const auto begin=Clock::now();
        for(;;){pump(window);auto s=status();if(done(s))return s;require(elapsed(begin)<timeout,"BRIDGE_HOST_TIMEOUT");Sleep(1);}
    }
    uint64_t submit(uint32_t kind,uint64_t ordinal=0){
        const auto begin=Clock::now();uint64_t id=0;ok(pv_submit(handle,kind,ordinal,&id),"BRIDGE_SUBMIT");
        report.submit_max_ms=std::max(report.submit_max_ms,elapsed(begin)*1000);++report.submitted;return id;
    }
    uint64_t open(const pv_open_options& o){
        const auto begin=Clock::now();uint64_t id=0;ok(pv_submit_open(handle,&o,&id),"BRIDGE_SUBMIT_OPEN");
        report.submit_max_ms=std::max(report.submit_max_ms,elapsed(begin)*1000);++report.submitted;return id;
    }
    pv_completion next(double timeout=30){
        auto c=abi<pv_completion>();const auto begin=Clock::now();
        for(;;){
            pump(window);const auto result=pv_poll_completion(handle,&c);
            if(result==PV_OK){++report.completions;return c;}
            require(result==PV_EMPTY&&elapsed(begin)<timeout,"BRIDGE_COMPLETION_TIMEOUT");Sleep(1);
        }
    }
    void expect(uint64_t id,uint32_t outcome=PV_DONE_OK,double timeout=30){
        auto c=next(timeout);
        if(c.request_id!=id||c.outcome!=outcome){
            if(c.error[0])throw std::runtime_error(c.error);
            throw std::runtime_error("BRIDGE_COMPLETION_MISMATCH");
        }
    }
    void command(uint32_t kind,uint64_t ordinal=0){expect(submit(kind,ordinal));}
    void shutdown(double timeout=60,uint64_t pending_open=0){
        const auto begin=Clock::now();ok(pv_request_shutdown(handle),"BRIDGE_SHUTDOWN");
        auto s=wait([](const pv_status& a){return a.state==PV_STATE_STOPPED;},timeout);
        require(!s.renderer_attached&&!s.error[0],"BRIDGE_SHUTDOWN_STATE");
        auto c=abi<pv_completion>();
        unsigned drained=0;
        while(pv_poll_completion(handle,&c)==PV_OK){
            ++report.completions;++drained;
            require(pending_open&&c.request_id==pending_open&&c.command==PV_CMD_OPEN&&
                (c.outcome==PV_DONE_OK||c.outcome==PV_DONE_CANCELLED),"BRIDGE_SHUTDOWN_ACK");
        }
        require(drained==(pending_open?1u:0u),"BRIDGE_SHUTDOWN_ACK_COUNT");
        require(status().outstanding_commands==0,"BRIDGE_UNREAD_COMPLETIONS");
        uint64_t id=0;require(pv_submit(handle,PV_CMD_PLAY,0,&id)==PV_SHUTTING_DOWN,"BRIDGE_SHUTDOWN_REJECT");
        ok(pv_destroy(handle),"BRIDGE_DESTROY");handle=nullptr;
        report.shutdown_ms=std::max(report.shutdown_ms,elapsed(begin)*1000);
    }
};
static void run(const pv_open_options& options,Window* window,Report& r){
    require(pv_abi_version()==PV_ABI_VERSION,"BRIDGE_ABI_VERSION");
    Session session(window,r);
    require(pv_destroy(session.handle)==PV_BUSY,"BRIDGE_PREMATURE_DESTROY");
    auto bad_status=abi<pv_status>();bad_status.abi_version=0;
    require(pv_get_status(session.handle,&bad_status)==PV_ABI_MISMATCH,"BRIDGE_VERSION_REJECT");
    uint64_t invalid=0;require(pv_submit(session.handle,99,0,&invalid)==PV_INVALID_ARGUMENT,"BRIDGE_COMMAND_REJECT");
    session.expect(session.submit(PV_CMD_PLAY),PV_DONE_REJECTED);
    r.abi_verified=true;
    auto bad=options;bad.paths[bad.stream_count-1]=L"?:\\pixelscope-invalid";
    session.expect(session.open(bad),PV_DONE_FAILED);
    require(session.status().state==PV_STATE_FAULTED,"BRIDGE_OPEN_FAULT");
    session.command(PV_CMD_CLOSE);
    // Prove the bridge copies caller-owned UTF-16 paths before returning.
    auto copied=options;std::wstring buffer=options.paths[0];copied.paths[0]=buffer.c_str();
    auto began=Clock::now();const auto request=session.open(copied);std::fill(buffer.begin(),buffer.end(),L'?');
    session.expect(request,PV_DONE_OK,options.index_seconds+60.0);r.open_ms=elapsed(began)*1000;
    auto info=session.status();require(info.state==PV_STATE_READY&&info.indexed_sets>=30,"BRIDGE_READY");
    r.copy_verified=true;const auto mid=info.indexed_sets/2;
    session.expect(session.submit(PV_CMD_SEEK,info.indexed_sets),PV_DONE_REJECTED);
    // Every admitted seek gets an acknowledgment, even a superseded request.
    const uint64_t ids[]={session.submit(PV_CMD_SEEK,0),session.submit(PV_CMD_SEEK,mid-1),session.submit(PV_CMD_SEEK,mid)};
    bool seen[3]{};
    for(int i=0;i<3;++i){
        auto c=session.next();int index=0;while(index<3&&ids[index]!=c.request_id)++index;
        require(index<3&&!seen[index]&&(c.outcome==PV_DONE_OK||(index!=2&&c.outcome==PV_DONE_SUPERSEDED)),"BRIDGE_SEEK_ACK");
        seen[index]=true;
    }
    session.wait([&](const pv_status& a){return a.state==PV_STATE_PAUSED&&a.has_position&&a.position==mid;});
    auto before=session.status();session.command(PV_CMD_PLAY);
    session.wait([&](const pv_status& a){return a.play_accepted>before.play_accepted;});
    session.command(PV_CMD_PAUSE);before=session.status();require(before.state==PV_STATE_PAUSED,"BRIDGE_PAUSE_STATE");
    Sleep(10);require(session.status().accepted==before.accepted,"BRIDGE_PAUSE_STALE");
    session.command(PV_CMD_STOP);before=session.status();require(before.state==PV_STATE_READY&&!before.has_position,"BRIDGE_STOP_STATE");
    // Full timed playback through DLL, including the same render owner thread
    // and original absolute-PTS scheduler; previous segment counters excluded.
    session.command(PV_CMD_PLAY);
    auto after=session.wait([](const pv_status& a){return a.state==PV_STATE_ENDED;},options.index_seconds+60.0);
    r.play_sets=after.play_sets-before.play_sets;r.play_accepted=after.play_accepted-before.play_accepted;
    r.play_presented=after.play_presented-before.play_presented;r.play_dropped=after.play_dropped-before.play_dropped;
    r.play_wall=after.play_wall_s-before.play_wall_s;r.queue_peak=after.queue_peak_sets;
    r.fps=r.play_wall>0?r.play_presented/r.play_wall:0;
    require(r.play_sets==after.indexed_sets&&r.play_accepted+r.play_dropped==r.play_sets&&r.queue_peak<=2,"BRIDGE_PLAY_ACCOUNTING");
    r.target=options.mode==PV_MODE_RENDER&&!options.preview&&after.width==3840&&after.height==2160&&options.index_seconds>=60&&
        r.play_dropped==0&&r.play_wall>=options.index_seconds-.001&&std::abs(r.fps-after.fps)<=after.fps*.005;
    began=Clock::now();session.command(PV_CMD_CLOSE);r.close_ms=elapsed(began)*1000;
    require(session.status().state==PV_STATE_CLOSED,"BRIDGE_CLOSE_STATE");
    session.expect(session.open(options),PV_DONE_OK,options.index_seconds+60.0);
    session.command(PV_CMD_SEEK,0);session.wait([](const pv_status& a){return a.state==PV_STATE_PAUSED&&a.has_position&&a.position==0;});
    r.reopen_verified=true;
    session.command(PV_CMD_PLAY);session.shutdown();
    // A second session: shutdown races an accepted OPEN, without waiting on
    // the host. If the owner already began opening, physical completion may
    // take the full index time; STOPPED always follows actual destruction.
    Session second(window,r);const auto pending=second.open(options);second.shutdown(options.index_seconds+60.0,pending);r.shutdown_verified=true;
    require(r.submitted==r.completions,"BRIDGE_REQUEST_ACCOUNTING");r.completed=true;
}
int wmain(int argc,wchar_t** argv){
    Report r;int status=0;
    try{
        require(argc>=5&&argc<=8,"usage: bridge_probe.exe sw/hw/render seconds native/preview input [input...]");
        const std::wstring mode=argv[1],seconds=argv[2],output=argv[3];auto o=abi<pv_open_options>();
        require(mode==L"sw"||mode==L"hw"||mode==L"render","BRIDGE_MODE");o.mode=mode==L"sw"?PV_MODE_SW:mode==L"hw"?PV_MODE_HW:PV_MODE_RENDER;
        r.mode=mode==L"sw"?"sw":mode==L"hw"?"hw":"render";size_t end=0;const auto duration=std::stoi(seconds,&end);
        require(end==seconds.size()&&duration>=1&&duration<=600,"BRIDGE_SECONDS");o.index_seconds=static_cast<uint32_t>(duration);r.seconds=o.index_seconds;
        require(output==L"native"||output==L"preview","BRIDGE_OUTPUT");o.preview=output==L"preview";r.preview=o.preview!=0;
        o.cache_mib=128;o.stream_count=static_cast<uint32_t>(argc-4);r.streams=o.stream_count;
        for(unsigned i=0;i<o.stream_count;++i)o.paths[i]=argv[i+4];
        std::unique_ptr<Window> window;
        if(o.mode==PV_MODE_RENDER){window=std::make_unique<Window>();o.hwnd=reinterpret_cast<uintptr_t>(window->handle);}
        run(o,window.get(),r);
    }catch(const std::exception& e){r.error=e.what();status=1;std::cerr<<"bridge failed: "<<e.what()<<"\n";}
    r.emit();return status;
}
