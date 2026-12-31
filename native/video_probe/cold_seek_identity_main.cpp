// Diagnostic only: real bounded SW keyframe seeks vs sequential pixel oracle.
// The production viewer/engine does not consume this result.
// Cold seek + continuation uses a fresh codec context; a reuse-only control
// reports any flush-related stale output without treating it as verified.
#include "mp4_sample_table.hpp"
extern "C" {
#include <libavcodec/avcodec.h>
#include <libavformat/avformat.h>
#include <libavutil/mem.h>
#include <libavutil/sha.h>
}
#include <array>
#include <atomic>
#include <condition_variable>
#include <functional>
#include <mutex>
#include <thread>
#include <chrono>
#include <cerrno>
#include <cstddef>
#include <iomanip>
#include <iostream>
#include <memory>
#include <set>

namespace {
using namespace probe::mp4;
using Clock=std::chrono::steady_clock;
constexpr size_t max_seek_video_packets=256;
constexpr size_t continuation_frames=12;
constexpr size_t max_demux_packets=250000;
constexpr auto reference_timeout=std::chrono::seconds(120);
constexpr auto seek_timeout=std::chrono::seconds(15);
struct FormatDelete{void operator()(AVFormatContext* p)const{if(p)avformat_close_input(&p);}};
struct CodecDelete{void operator()(AVCodecContext* p)const{avcodec_free_context(&p);}};
struct PacketDelete{void operator()(AVPacket* p)const{av_packet_free(&p);}};
struct FrameDelete{void operator()(AVFrame* p)const{av_frame_free(&p);}};
struct ShaDelete{void operator()(AVSHA* p)const{av_free(p);}};
struct Evidence{
    std::array<uint8_t,32> pixels{};
    int width=0,height=0,format=0,transfer=0,primaries=0,matrix=0,range=0,chroma=0;
    bool operator==(const Evidence& a)const{
        return pixels==a.pixels&&width==a.width&&height==a.height&&format==a.format&&
            transfer==a.transfer&&primaries==a.primaries&&matrix==a.matrix&&range==a.range&&chroma==a.chroma;
    }
};
Evidence evidence(const AVFrame& f){
    check(!(f.flags&(AV_FRAME_FLAG_CORRUPT|AV_FRAME_FLAG_INTERLACED))&&f.decode_error_flags==0,"IDENTITY_INVALID_FRAME");
    check(f.width>0&&f.height>0&&f.width<=3840&&f.height<=3840&&
          int64_t(f.width)*f.height<=3840ll*2160,"IDENTITY_FRAME_SIZE_LIMIT");
    check(f.format==AV_PIX_FMT_YUV420P||f.format==AV_PIX_FMT_YUV420P10LE,"IDENTITY_UNSUPPORTED_PIXEL_FORMAT");
    const int bytes=f.format==AV_PIX_FMT_YUV420P10LE?2:1;
    std::unique_ptr<AVSHA,ShaDelete> sha(av_sha_alloc());
    check(bool(sha)&&av_sha_init(sha.get(),256)==0,"IDENTITY_HASH_INIT");
    for(int plane=0;plane<3;++plane){
        const int w=(plane?(f.width+1)/2:f.width)*bytes;
        const int h=plane?(f.height+1)/2:f.height;
        const auto pitch=int64_t(f.linesize[plane]);
        check(f.data[plane]&&(pitch<0?-pitch:pitch)>=w,"IDENTITY_FRAME_STRIDE");
        for(int y=0;y<h;++y)
            av_sha_update(sha.get(),f.data[plane]+static_cast<std::ptrdiff_t>(y)*f.linesize[plane],static_cast<unsigned>(w));
    }
    Evidence out;
    av_sha_final(sha.get(),out.pixels.data());
    out.width=f.width;out.height=f.height;out.format=f.format;
    out.transfer=f.color_trc;out.primaries=f.color_primaries;out.matrix=f.colorspace;
    out.range=f.color_range;out.chroma=f.chroma_location;
    return out;
}

class Reader{
    const Map& map_;
    Clock::time_point deadline_;
    std::unique_ptr<AVFormatContext,FormatDelete> fmt_;
    std::unique_ptr<AVCodecContext,CodecDelete> codec_;
    std::unique_ptr<AVPacket,PacketDelete> packet_{av_packet_alloc()};
    std::unique_ptr<AVFrame,FrameDelete> frame_{av_frame_alloc()};
    int stream_=-1;
    const AVCodec* decoder_=nullptr;
    bool fresh_seek_=true;
    bool flushing_=false,eof_=false,reference_=true;
    size_t video_limit_=0,anchor_=0,demux_=0,video_=0,frames_=0;
    std::optional<size_t> next_packet_,first_packet_;
    const std::atomic<bool>* cancel_=nullptr;
    std::function<void()> after_packet_;
    bool cancelled()const{return cancel_&&cancel_->load(std::memory_order_acquire);}
    static int interrupt(void* opaque){
        const auto* self=static_cast<Reader*>(opaque);
        return self->cancelled()||Clock::now()>=self->deadline_?1:0;
    }
    void time_check()const{
        check(!cancelled(),"IDENTITY_CANCELLED");
        check(Clock::now()<deadline_,"IDENTITY_TIME_LIMIT");
    }
    void verify_packet(const AVPacket& p){
        check(!(p.flags&AV_PKT_FLAG_CORRUPT),"IDENTITY_CORRUPT_PACKET");
        if(!next_packet_){
            const auto it=std::lower_bound(map_.samples.begin(),map_.samples.end(),p.dts,
                [](const Sample& s,int64_t dts){return s.dts<dts;});
            check(it!=map_.samples.end()&&it->dts==p.dts,"IDENTITY_UNINDEXED_PACKET");
            next_packet_=static_cast<size_t>(it-map_.samples.begin());
            check(*next_packet_<=anchor_,"IDENTITY_SEEK_AFTER_ANCHOR");
            first_packet_=next_packet_;
        }
        check(*next_packet_<map_.samples.size(),"IDENTITY_EXTRA_PACKET");
        const auto& s=map_.samples[*next_packet_];
        check(p.pts==s.pts&&p.dts==s.dts&&p.pos>=0&&uint64_t(p.pos)==s.offset&&p.size>0&&
            uint32_t(p.size)==s.size&&bool(p.flags&AV_PKT_FLAG_KEY)==s.key&&
            bool(p.flags&AV_PKT_FLAG_DISCARD)==s.discard,"IDENTITY_PACKET_MAP_MISMATCH");
        ++*next_packet_;
    }
    void open_codec(){
        codec_.reset();
        const auto* s=fmt_->streams[stream_];
        codec_.reset(avcodec_alloc_context3(decoder_));
        check(bool(codec_)&&avcodec_parameters_to_context(codec_.get(),s->codecpar)>=0,"IDENTITY_CODEC_PARAMS");
        codec_->thread_count=1;codec_->pkt_timebase=s->time_base;
        codec_->max_pixels=4096ll*2304;codec_->err_recognition=AV_EF_EXPLODE;
        check(avcodec_open2(codec_.get(),decoder_,nullptr)>=0,"IDENTITY_CODEC_OPEN");
    }
public:
    Reader(const std::filesystem::path& source,const Map& map,bool fresh_seek=true):map_(map),deadline_(Clock::now()+reference_timeout),fresh_seek_(fresh_seek){
        check(bool(packet_)&&bool(frame_),"IDENTITY_ALLOC");
        auto* raw=avformat_alloc_context();
        check(raw,"IDENTITY_ALLOC");
        raw->interrupt_callback={interrupt,this};
        const auto utf8=source.u8string();
        const auto result=avformat_open_input(&raw,utf8.c_str(),nullptr,nullptr);
        fmt_.reset(raw);
        check(result>=0&&fmt_,"IDENTITY_OPEN");
        check(avformat_find_stream_info(fmt_.get(),nullptr)>=0,"IDENTITY_STREAM_INFO");
        const AVCodec* codec=nullptr;
        stream_=av_find_best_stream(fmt_.get(),AVMEDIA_TYPE_VIDEO,-1,-1,&codec,0);
        check(stream_>=0&&codec,"IDENTITY_VIDEO_STREAM");
        const auto* s=fmt_->streams[stream_];
        check(s->time_base.num==1&&s->time_base.den>0&&uint32_t(s->time_base.den)==map.timescale&&
              s->start_time==0&&s->duration>=0&&uint64_t(s->duration)==map.duration,
              "IDENTITY_STREAM_TIME_BASE");
        check((map.codec=="h264"&&codec->id==AV_CODEC_ID_H264)||(map.codec=="hevc"&&codec->id==AV_CODEC_ID_HEVC),
              "IDENTITY_CODEC_MISMATCH");
        check(s->codecpar->width>0&&s->codecpar->height>0&&s->codecpar->width<=3840&&
            s->codecpar->height<=3840&&int64_t(s->codecpar->width)*s->codecpar->height<=3840ll*2160,
            "IDENTITY_FRAME_SIZE_LIMIT");
        check(fmt_->pb&&(fmt_->pb->seekable&AVIO_SEEKABLE_NORMAL),"IDENTITY_NOT_SEEKABLE");
        decoder_=codec;open_codec();
        next_packet_=0;video_limit_=map.samples.size();
    }
    size_t video_packets()const{return video_;}
    size_t frames()const{return frames_;}
    std::optional<size_t> first_packet()const{return first_packet_;}
    void set_cancel(const std::atomic<bool>* cancel,std::function<void()> after_packet={}){
        cancel_=cancel;after_packet_=std::move(after_packet);
    }
    void checkpoint()const{time_check();}
    void seek(size_t anchor,size_t limit){
        deadline_=Clock::now()+seek_timeout;
        time_check();
        check(anchor<map_.samples.size()&&limit>0&&limit<=max_seek_video_packets,"IDENTITY_SEEK_BUDGET");
        av_frame_unref(frame_.get());av_packet_unref(packet_.get());
        const auto seek_result=av_seek_frame(fmt_.get(),stream_,map_.samples[anchor].dts,AVSEEK_FLAG_BACKWARD);
        time_check();
        check(seek_result>=0,"IDENTITY_KEY_SEEK_FAILED");
        if(fresh_seek_)open_codec();else avcodec_flush_buffers(codec_.get());
        time_check();
        reference_=false;anchor_=anchor;video_limit_=limit;video_=demux_=frames_=0;
        flushing_=eof_=false;next_packet_.reset();first_packet_.reset();
    }
    AVFrame* next(){
        time_check();
        if(eof_)return nullptr;
        av_frame_unref(frame_.get());
        for(;;){
            time_check();
            const auto received=avcodec_receive_frame(codec_.get(),frame_.get());
            time_check();
            if(received==0){++frames_;check(reference_||video_>0,"IDENTITY_STALE_FRAME_BEFORE_PACKET");return frame_.get();}
            if(received==AVERROR_EOF){
                eof_=true;
                check(next_packet_&&*next_packet_==map_.samples.size(),"IDENTITY_PACKET_EOF");
                return nullptr;
            }
            check(received==AVERROR(EAGAIN)&&!flushing_,"IDENTITY_RECEIVE_FAILED");
            for(;;){
                time_check();
                check(demux_<max_demux_packets,"IDENTITY_DEMUX_BUDGET");
                const auto read=av_read_frame(fmt_.get(),packet_.get());
                time_check();
                if(read==AVERROR_EOF){
                    check(avcodec_send_packet(codec_.get(),nullptr)>=0,"IDENTITY_FLUSH_FAILED");
                    flushing_=true;break;
                }
                check(read>=0,"IDENTITY_DEMUX_FAILED");++demux_;
                if(packet_->stream_index==stream_){
                    check(video_<video_limit_,"IDENTITY_VIDEO_PACKET_BUDGET");
                    verify_packet(*packet_);
                    ++video_;
                    const auto sent=avcodec_send_packet(codec_.get(),packet_.get());
                    av_packet_unref(packet_.get());
                    time_check();
                    check(sent>=0,"IDENTITY_SEND_FAILED");
                    if(after_packet_)after_packet_();
                    time_check();break;
                }
                av_packet_unref(packet_.get());
            }
        }
    }
};

std::vector<Evidence> reference(const std::filesystem::path& source,const Map& map){
    Reader reader(source,map);
    std::vector<Evidence> out;out.reserve(map.presentation.size());
    while(auto* f=reader.next()){
        const auto i=out.size();
        check(i<map.presentation.size()&&f->best_effort_timestamp==map.samples[map.presentation[i].sample].pts,
              "IDENTITY_REFERENCE_PTS_MISMATCH");
        out.push_back(evidence(*f));
    }
    check(out.size()==map.presentation.size()&&reader.video_packets()==map.samples.size(),
          "IDENTITY_REFERENCE_EOF_MISMATCH");
    return out;
}
struct Trial{
    size_t target=0,key=0,packets=0,frames=0,continued=0;
    bool eof_verified=false;
    double ms=0;
    std::optional<double> target_ms;
    std::optional<size_t> first_packet,first_ordinal;
    std::string reason;
    bool matched()const{return reason.empty();}
};
std::string fixed_reason(const std::exception& e){
    const std::string r=e.what();
    if((r.compare(0,9,"IDENTITY_")==0||r.compare(0,4,"MP4_")==0)&&
       r.find_first_not_of("ABCDEFGHIJKLMNOPQRSTUVWXYZ_0123456789")==std::string::npos)return r;
    return "IDENTITY_UNEXPECTED_ERROR";
}
Trial random_trial(Reader& reader,const Map& map,const std::vector<Evidence>& oracle,size_t target,
                   const std::function<void()>& on_target={},size_t budget_cap=max_seek_video_packets){
    const auto& p=map.presentation[target];
    Trial result;result.target=target;result.key=p.key_candidate;
    const auto started=Clock::now();
    bool sought=false;
    try{
        // Count actual submitted video packets, not just returned frames.
        const auto distance=p.sample-p.key_candidate;
        check(distance<max_seek_video_packets,"IDENTITY_GOP_BUDGET");
        // Allow a small bounded reorder/preroll margin, not a full prefix replay.
        const auto last=std::min(oracle.size()-1,target+continuation_frames);
        const auto budget=std::min(budget_cap,distance+33+continuation_frames);
        reader.seek(p.key_candidate,budget);sought=true;
        std::optional<size_t> previous;
        bool matched=false;
        while(auto* f=reader.next()){
            const auto pts=f->best_effort_timestamp;
            const auto it=std::lower_bound(map.presentation.begin(),map.presentation.end(),pts,
                [&](const Presentation& row,int64_t value){return map.samples[row.sample].pts<value;});
            check(it!=map.presentation.end()&&map.samples[it->sample].pts==pts,"IDENTITY_UNINDEXED_FRAME");
            const auto i=static_cast<size_t>(it-map.presentation.begin());
            check(i<=last&&(!previous||i==*previous+1),"IDENTITY_SEEK_DISCONTINUITY");
            check(matched||i<=target,"IDENTITY_SEEK_OVERSHOT");
            check(evidence(*f)==oracle[i],"IDENTITY_PIXEL_OR_COLOR_MISMATCH");
            if(!previous)result.first_ordinal=i;
            previous=i;
            if(i==target){
                matched=true;
                result.target_ms=std::chrono::duration<double,std::milli>(Clock::now()-started).count();
                if(on_target)on_target();
            }
            if(i>target)++result.continued;
            reader.checkpoint();
            if(i==last)break;
        }
        check(matched,"IDENTITY_TARGET_NOT_DECODED");
        check(result.continued==last-target,"IDENTITY_CONTINUATION_INCOMPLETE");
        if(last==oracle.size()-1){
            check(!reader.next(),"IDENTITY_EXTRA_FRAME_AFTER_TAIL");
            result.eof_verified=true;
        }
        reader.checkpoint();
    }catch(const std::exception& e){result.reason=fixed_reason(e);}
    if(sought){result.packets=reader.video_packets();result.frames=reader.frames();result.first_packet=reader.first_packet();}
    result.ms=std::chrono::duration<double,std::milli>(Clock::now()-started).count();
    return result;
}
// Deterministic external cancellation request: the caller thread never touches
// FFmpeg objects. The reader owner reaches a specific checkpoint, waits for
// the caller's atomic cancellation, then detects it before publishing a result.
class CancelGate{
public:
    std::atomic<bool> requested{false};
private:
    std::mutex mutex_;
    std::condition_variable cv_;
    bool reached_=false,done_=false;
    std::thread caller_;
public:
    CancelGate():caller_([this]{
        std::unique_lock<std::mutex> lock(mutex_);
        cv_.wait(lock,[this]{return reached_||done_;});
        if(reached_)requested.store(true,std::memory_order_release);
        done_=true;cv_.notify_all();
    }){}
    ~CancelGate(){
        {std::lock_guard<std::mutex> lock(mutex_);done_=true;cv_.notify_all();}
        caller_.join();
    }
    void reach(){
        std::unique_lock<std::mutex> lock(mutex_);
        reached_=true;cv_.notify_all();
        cv_.wait(lock,[this]{return done_;});
    }
};
struct CancellationProof{
    Trial interrupted,recovery;
    const char* phase;
    bool pass()const{return interrupted.reason=="IDENTITY_CANCELLED"&&recovery.matched()&&recovery.eof_verified;}
};
CancellationProof cancellation_trial(Reader& reader,const Map& map,
                                      const std::vector<Evidence>& oracle,bool at_target){
    CancelGate gate;
    const auto ordinal=oracle.size()/2;
    Trial interrupted;
    {
        struct Detach { Reader& reader; ~Detach(){reader.set_cancel(nullptr);} } detach{reader};
        reader.set_cancel(&gate.requested,at_target?std::function<void()>{}:[&]{gate.reach();});
        interrupted=random_trial(reader,map,oracle,ordinal,at_target?std::function<void()>{[&]{gate.reach();}}:std::function<void()>{});
    }
    // Force a fresh seek/flush on the SAME reader after cancellation, not a
    // new reader. A cold seek replaces the codec context. Verify through the tail.
    auto recovery=random_trial(reader,map,oracle,oracle.size()-1);
    return {std::move(interrupted),std::move(recovery),at_target?"after_target":"after_packet"};
}
std::vector<size_t> targets(const Map& map){
    const auto count=map.presentation.size();
    std::set<size_t> chosen{0,count-1,count/4,count/2,count-count/4-1};
    if(count>1)chosen.insert(1);
    // Both sides of key boundaries and fixed pseudorandom positions.
    size_t boundaries=0;
    for(size_t i=0;i<count&&boundaries<4;++i)
        if(map.presentation[i].sample==map.presentation[i].key_candidate){
            if(i)chosen.insert(i-1);
            chosen.insert(i);if(i+1<count)chosen.insert(i+1);++boundaries;
        }
    uint32_t random=17;
    for(size_t i=0;i<8;++i){random=random*1664525u+1013904223u;chosen.insert(random%count);}
    // Mix jump direction; do not allow sequential natural cursor continuation.
    std::vector<size_t> ordered(chosen.begin(),chosen.end()),mixed;
    size_t lo=0,hi=ordered.size();
    while(lo<hi){mixed.push_back(ordered[--hi]);if(lo<hi)mixed.push_back(ordered[lo++]);}
    return mixed;
}
int run(const std::filesystem::path& path,bool require_all){
    try{
        const auto size=std::filesystem::file_size(path);
        const auto stamp=std::filesystem::last_write_time(path);
        const auto map=read_map(path);
        const auto started=Clock::now();
        const auto oracle=reference(path,map);
        const auto reference_ms=std::chrono::duration<double,std::milli>(Clock::now()-started).count();
        Reader reader(path,map);
        Reader reused(path,map,false);
        std::vector<Trial> trials,reused_trials;
        for(const auto target:targets(map)){
            trials.push_back(random_trial(reader,map,oracle,target));
            reused_trials.push_back(random_trial(reused,map,oracle,target));
        }
        const std::array<CancellationProof,2> cancellations{
            cancellation_trial(reader,map,oracle,false),cancellation_trial(reader,map,oracle,true)};
        const bool cancel_pass=cancellations[0].pass()&&cancellations[1].pass();
        // A forced one-packet attempt must never report a matched multi-frame
        // continuation. A fresh seek must recover without reopening the file.
        bool budget_pass=true;const bool budget_tested=oracle.size()>1;
        if(budget_tested){
            const auto limited=random_trial(reader,map,oracle,0,{},1);
            const auto recovered=random_trial(reader,map,oracle,oracle.size()-1);
            budget_pass=limited.reason=="IDENTITY_VIDEO_PACKET_BUDGET"&&recovered.matched()&&recovered.eof_verified;
        }
        check(size==std::filesystem::file_size(path)&&stamp==std::filesystem::last_write_time(path),
              "IDENTITY_SOURCE_CHANGED");
        size_t verified=0,peak=0,continued=0,eof_verified=0;
        for(const auto& r:trials){if(r.matched()){++verified;continued+=r.continued;eof_verified+=r.eof_verified?1:0;}peak=std::max(peak,r.packets);}
        std::cout<<std::fixed<<std::setprecision(3)
                 <<"{\"reference_match\":true,\"reference_frames\":"<<oracle.size()
                 <<",\"reference_ms\":"<<reference_ms<<",\"verified\":"<<verified
                 <<",\"fallbacks\":"<<trials.size()-verified<<",\"peak_video_packets\":"<<peak
                 <<",\"continued_frames\":"<<continued<<",\"eof_verified_trials\":"<<eof_verified
                 <<",\"budget_fallback_tested\":"<<(budget_tested?"true":"false")
                 <<",\"budget_fallback_pass\":"<<(budget_pass?"true":"false")
                 <<",\"reuse_fallbacks\":"<<std::count_if(reused_trials.begin(),reused_trials.end(),[](const auto& r){return !r.matched();})
                 <<",\"reuse_failures\":[";
        bool first_failure=true;
        for(const auto& r:reused_trials)if(!r.matched()){
            if(!first_failure)std::cout<<',';
            first_failure=false;
            std::cout<<"{\"ordinal\":"<<r.target<<",\"reason\":\""<<r.reason<<"\"}";
        }
        std::cout<<"],\"cancel_pass\":"<<(cancel_pass?"true":"false")<<",\"cancellations\":[";
        for(size_t i=0;i<cancellations.size();++i){
            const auto& c=cancellations[i];if(i)std::cout<<',';
            std::cout<<"{\"phase\":\""<<c.phase<<"\",\"cancelled\":"<<(c.interrupted.reason=="IDENTITY_CANCELLED"?"true":"false")
                     <<",\"recovery_match\":"<<(c.recovery.matched()?"true":"false")<<",\"recovery_eof\":"<<(c.recovery.eof_verified?"true":"false")<<'}';
        }
        std::cout<<"],\"trials\":[";
        for(size_t i=0;i<trials.size();++i){
            const auto& r=trials[i];if(i)std::cout<<',';
            std::cout<<"{\"ordinal\":"<<r.target<<",\"key_sample\":"<<r.key
                     <<",\"first_packet\":"<<(r.first_packet?std::to_string(*r.first_packet):"null")
                     <<",\"first_ordinal\":"<<(r.first_ordinal?std::to_string(*r.first_ordinal):"null")
                     <<",\"video_packets\":"<<r.packets<<",\"decoded_frames\":"<<r.frames
                     <<",\"continued\":"<<r.continued<<",\"eof_verified\":"<<(r.eof_verified?"true":"false")
                     <<",\"target_ms\":";
            if(r.target_ms)std::cout<<*r.target_ms;else std::cout<<"null";
            std::cout<<",\"total_trial_ms\":"<<r.ms<<",\"matched\":"<<(r.matched()?"true":"false")<<",\"reason\":";
            if(r.matched())std::cout<<"null";else std::cout<<'\"'<<r.reason<<'\"';
            std::cout<<'}';
        }
        std::cout<<"]}\n";
        // Fallback is safe and expected for conservative candidates. Require
        // at least one actual successful comparison AND cancellation/tail and
        // budget-recovery proofs; fixtures may additionally require all. A
        // long-GOP clip may be ineligible even if some ordinary trials match.
        return verified>0&&cancel_pass&&budget_pass&&(!require_all||verified==trials.size())?0:1;
    }catch(const std::exception& e){
        std::cout<<"{\"reference_match\":false,\"reason\":\""<<fixed_reason(e)<<"\"}\n";
        return 1;
    }
}
} // namespace

#ifdef _WIN32
int wmain(int argc,wchar_t** argv){
    if(argc!=2&&(argc!=3||std::wstring(argv[2])!=L"--require-all"))return 2;
    return run(argv[1],argc==3);
}
#else
int main(int argc,char** argv){
    if(argc!=2&&(argc!=3||std::string(argv[2])!="--require-all"))return 2;
    return run(argv[1],argc==3);
}
#endif
