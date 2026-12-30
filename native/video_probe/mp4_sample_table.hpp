#pragma once
// Conservative, metadata-only candidate map for non-fragmented MOV/MP4.
// This is not a verified decoded frame index and does not authorize a seek.
#include <algorithm>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <limits>
#include <optional>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace probe::mp4 {
constexpr size_t max_samples = 18000;
constexpr uint64_t max_moov_bytes = 16 * 1024 * 1024;
constexpr size_t max_boxes = 4096;
constexpr uint64_t max_timescale = 1000000000;
using Bytes = std::vector<uint8_t>;

struct Sample {
    int64_t pts=0,dts=0;
    uint32_t decode_delta=0,size=0;
    uint64_t offset=0;
    bool key=false,discard=false;
};
struct Presentation {
    size_t sample=0,key_candidate=0;
};
struct Map {
    std::string codec;
    uint32_t timescale=0;
    uint64_t duration=0,file_size=0,metadata_bytes=0;
    std::vector<Sample> samples; // decode/sample order, NOT presentation order
    std::vector<Presentation> presentation;
};
inline void check(bool ok,const char* reason){if(!ok)throw std::runtime_error(reason);}

namespace detail {
struct Box{
    std::string type;
    size_t begin=0,end=0; // payload bounds
};
using Range=std::pair<uint64_t,uint64_t>;
inline uint32_t u32(const Bytes& b,size_t p,size_t end){
    check(p<=end&&end-p>=4&&end<=b.size(),"MP4_TRUNCATED_FIELD");
    return (uint32_t(b[p])<<24)|(uint32_t(b[p+1])<<16)|(uint32_t(b[p+2])<<8)|b[p+3];
}
inline uint64_t u64(const Bytes& b,size_t p,size_t end){
    const auto hi=u32(b,p,end);
    return (uint64_t(hi)<<32)|u32(b,p+4,end);
}
inline std::string type(const Bytes& b,size_t p,size_t end){
    check(p<=end&&end-p>=4&&end<=b.size(),"MP4_TRUNCATED_BOX_TYPE");
    return std::string(reinterpret_cast<const char*>(b.data()+p),4);
}
inline Box next(const Bytes& b,size_t& pos,size_t end){
    check(pos<=end&&end-pos>=8,"MP4_TRUNCATED_BOX");
    uint64_t size=u32(b,pos,end);
    const auto kind=type(b,pos+4,end);
    size_t header=8;
    if(size==1){size=u64(b,pos+8,end);header=16;}
    check(size>=header&&size<=end-pos,"MP4_BOX_SIZE");
    const auto old=pos;
    pos+=static_cast<size_t>(size);
    return {kind,old+header,pos};
}
inline std::vector<Box> children(const Bytes& b,size_t begin,size_t end){
    std::vector<Box> out;
    while(begin<end){
        check(out.size()<max_boxes,"MP4_BOX_LIMIT");
        out.push_back(next(b,begin,end));
    }
    return out;
}
inline std::optional<Box> find(const std::vector<Box>& boxes,const char* name){
    std::optional<Box> out;
    for(const auto& box:boxes)if(box.type==name){
        check(!out,"MP4_DUPLICATE_BOX");
        out=box;
    }
    return out;
}
inline Box one(const std::vector<Box>& boxes,const char* name){
    const auto box=find(boxes,name);
    check(bool(box),"MP4_REQUIRED_BOX");
    return *box;
}
inline uint32_t value(const Bytes& b,const Box& box,size_t offset){
    check(offset<=box.end-box.begin,"MP4_TRUNCATED_FIELD");
    return u32(b,box.begin+offset,box.end);
}
inline uint64_t wide(const Bytes& b,const Box& box,size_t offset){
    check(offset<=box.end-box.begin,"MP4_TRUNCATED_FIELD");
    return u64(b,box.begin+offset,box.end);
}
inline uint32_t zero_version(const Bytes& b,const Box& box){
    check(value(b,box,0)==0,"MP4_UNSUPPORTED_FULLBOX");
    return value(b,box,4);
}
inline void length(const Box& box,size_t expected){
    check(box.end-box.begin==expected,"MP4_TABLE_LENGTH");
}
struct Clock{uint32_t scale;uint64_t duration;};
inline Clock clock(const Bytes& b,const Box& box){
    const auto version=value(b,box,0);
    check(version==0||version==0x01000000,"MP4_UNSUPPORTED_CLOCK");
    const auto scale=value(b,box,version?20:12);
    const auto duration=version?wide(b,box,24):value(b,box,16);
    check(scale>0&&scale<=max_timescale,"MP4_TIMESCALE");
    return {scale,duration};
}
inline std::vector<uint32_t> runs(const Bytes& b,const Box& box,size_t samples,bool positive){
    const auto entries=zero_version(b,box); // ctts v1 signed offsets deliberately unsupported
    check(entries>0&&entries<=samples,"MP4_RUN_COUNT");
    length(box,8+size_t(entries)*8);
    std::vector<uint32_t> out;
    out.reserve(samples);
    for(size_t i=0;i<entries;++i){
        const auto n=value(b,box,8+i*8),v=value(b,box,12+i*8);
        check(n>0&&n<=samples-out.size()&&(!positive||v>0),"MP4_RUN_LENGTH");
        out.insert(out.end(),n,v);
    }
    check(out.size()==samples,"MP4_RUN_TOTAL");
    return out;
}
inline uint64_t rescale_duration(uint64_t duration,uint32_t from,uint32_t to){
    // Nearest integer, without multiplying the complete 64-bit duration.
    const auto q=duration/from,r=duration%from;
    check(q<=600,"MP4_DURATION_LIMIT");
    return q*to+(r*to+from/2)/from;
}
inline std::string sample_description(const Bytes& b,const Box& stsd,const Box& dref){
    check(zero_version(b,stsd)==1&&zero_version(b,dref)==1,"MP4_MULTIPLE_DESCRIPTIONS_OR_REFERENCES");
    const auto desc=children(b,stsd.begin+8,stsd.end);
    const auto refs=children(b,dref.begin+8,dref.end);
    check(desc.size()==1&&refs.size()==1,"MP4_DESCRIPTION_COUNT");
    const auto& entry=desc[0];
    check(refs[0].type=="url "&&value(b,refs[0],0)==1&&refs[0].end-refs[0].begin==4,
          "MP4_EXTERNAL_DATA_REFERENCE");
    check(entry.end-entry.begin>=78,"MP4_VISUAL_SAMPLE_ENTRY");
    check((value(b,entry,4)&0xffffu)==1,"MP4_EXTERNAL_DATA_REFERENCE");
    const bool avc=entry.type=="avc1"||entry.type=="avc3";
    check(avc||entry.type=="hvc1"||entry.type=="hev1","MP4_UNSUPPORTED_CODEC");
    const auto extensions=children(b,entry.begin+78,entry.end);
    (void)one(extensions,avc?"avcC":"hvcC");
    return avc?"h264":"hevc";
}
inline bool in_mdat(uint64_t start,uint64_t end,const std::vector<Range>& mdats){
    for(const auto& range:mdats)if(start>=range.first&&end<=range.second)return true;
    return false;
}
inline Map parse(const Bytes& b,const std::vector<Range>& mdats,uint64_t file_size){
    Map out;out.file_size=file_size;
    const auto moov=children(b,0,b.size());
    check(!find(moov,"mvex"),"MP4_FRAGMENTED");
    const auto movie=clock(b,one(moov,"mvhd"));
    std::optional<Box> video,video_mdia;
    for(const auto& track:moov)if(track.type=="trak"){
        const auto mdia=one(children(b,track.begin,track.end),"mdia");
        const auto hdlr=one(children(b,mdia.begin,mdia.end),"hdlr");
        check(hdlr.end-hdlr.begin>=12,"MP4_HANDLER");
        if(type(b,hdlr.begin+8,hdlr.end)=="vide"){
            check(!video,"MP4_MULTIPLE_VIDEO_TRACKS");
            video=track;video_mdia=mdia;
        }
    }
    check(bool(video),"MP4_VIDEO_TRACK_MISSING");
    const auto track=children(b,video->begin,video->end);
    const auto mdia=children(b,video_mdia->begin,video_mdia->end);
    const auto media=clock(b,one(mdia,"mdhd"));
    out.timescale=media.scale;
    check(media.duration>0&&media.duration<=uint64_t(601)*media.scale,"MP4_MEDIA_DURATION");
    uint64_t media_time=0;
    out.duration=media.duration;
    const auto edts=find(track,"edts");
    if(edts){
        const auto elst=one(children(b,edts->begin,edts->end),"elst");
        const auto version=value(b,elst,0);
        check((version==0||version==0x01000000)&&value(b,elst,4)==1,"MP4_UNSUPPORTED_EDIT_LIST");
        length(elst,version?28:20);
        const auto edit_duration=version?wide(b,elst,8):value(b,elst,8);
        media_time=version?wide(b,elst,16):value(b,elst,12);
        // Reject negative/empty edits, non-unit rate, multiple segments.
        check(media_time<=media.duration&&value(b,elst,version?24:16)==0x10000,"MP4_UNSUPPORTED_EDIT_LIST");
        out.duration=rescale_duration(edit_duration,movie.scale,media.scale);
    }
    check(out.duration>0&&out.duration<=uint64_t(600)*media.scale,"MP4_DURATION_LIMIT");
    const auto minf_box=one(mdia,"minf");
    const auto minf=children(b,minf_box.begin,minf_box.end);
    const auto dinf=one(minf,"dinf"),stbl_box=one(minf,"stbl");
    const auto stbl=children(b,stbl_box.begin,stbl_box.end);
    out.codec=sample_description(b,one(stbl,"stsd"),one(children(b,dinf.begin,dinf.end),"dref"));
    check(!find(stbl,"stz2"),"MP4_UNSUPPORTED_SAMPLE_SIZE");
    const auto stsz=one(stbl,"stsz");
    check(value(b,stsz,0)==0,"MP4_UNSUPPORTED_FULLBOX");
    const auto fixed_size=value(b,stsz,4),count=value(b,stsz,8);
    check(count>0&&count<=max_samples,"MP4_SAMPLE_LIMIT");
    length(stsz,12+(fixed_size?0:size_t(count)*4));
    const auto deltas=runs(b,one(stbl,"stts"),count,true);
    std::vector<uint32_t> offsets(count,0);
    if(auto ctts=find(stbl,"ctts"))offsets=runs(b,*ctts,count,false);
    std::vector<bool> key(count,true);
    if(auto stss=find(stbl,"stss")){
        const auto n=zero_version(b,*stss);
        check(n>0&&n<=count,"MP4_SYNC_COUNT");
        length(*stss,8+size_t(n)*4);key.assign(count,false);
        uint32_t previous=0;
        for(size_t i=0;i<n;++i){
            const auto index=value(b,*stss,8+i*4);
            check(index>previous&&index<=count,"MP4_SYNC_ORDER");
            key[index-1]=true;previous=index;
        }
    }
    const auto stco=find(stbl,"stco"),co64=find(stbl,"co64");
    check(bool(stco)!=bool(co64),"MP4_CHUNK_OFFSET_TABLE");
    const auto chunks_box=stco?*stco:*co64;
    const auto chunks=zero_version(b,chunks_box);
    check(chunks>0&&chunks<=count,"MP4_CHUNK_COUNT");
    const size_t stride=stco?4:8;
    length(chunks_box,8+size_t(chunks)*stride);
    const auto stsc=one(stbl,"stsc");
    const auto mappings=zero_version(b,stsc);
    check(mappings>0&&mappings<=chunks,"MP4_CHUNK_MAPPING_COUNT");
    length(stsc,8+size_t(mappings)*12);
    struct ChunkRun{uint32_t first,per;};
    std::vector<ChunkRun> chunk_runs;
    for(size_t i=0;i<mappings;++i){
        const auto first=value(b,stsc,8+i*12),per=value(b,stsc,12+i*12);
        check(first>0&&first<=chunks&&per>0&&per<=count&&value(b,stsc,16+i*12)==1,
              "MP4_CHUNK_MAPPING");
        check(i?first>chunk_runs.back().first:first==1,"MP4_CHUNK_MAPPING_ORDER");
        chunk_runs.push_back({first,per});
    }
    out.samples.reserve(count);
    std::vector<Range> extents;
    uint64_t dts=0;
    size_t run=0;
    for(size_t chunk=0;chunk<chunks;++chunk){
        if(run+1<chunk_runs.size()&&chunk_runs[run+1].first==chunk+1)++run;
        auto pos=stco?value(b,chunks_box,8+chunk*stride):wide(b,chunks_box,8+chunk*stride);
        for(uint32_t j=0;j<chunk_runs[run].per;++j){
            const auto index=out.samples.size();
            check(index<count,"MP4_CHUNK_SAMPLE_COUNT");
            const auto size=fixed_size?fixed_size:value(b,stsz,12+index*4);
            check(size>0&&pos<=file_size&&size<=file_size-pos&&in_mdat(pos,pos+size,mdats),
                  "MP4_SAMPLE_OUTSIDE_MDAT");
            const auto pts=int64_t(dts)+offsets[index]-int64_t(media_time);
            check(pts>=0,"MP4_LEADING_EDIT_UNSUPPORTED");
            const bool discard=uint64_t(pts)>=out.duration;
            check(!discard||bool(edts),"MP4_PRESENTATION_RANGE");
            out.samples.push_back({pts,int64_t(dts)-int64_t(media_time),deltas[index],size,pos,key[index],discard});
            extents.emplace_back(pos,pos+size);
            pos+=size;dts+=deltas[index];
        }
    }
    // An edited VFR track may have distinct decode and presentation extents.
    // Do not equate stts decode duration to mdhd presentation duration when
    // an edit supplies the actual presentation interval. Bound both instead.
    check(out.samples.size()==count&&dts<=uint64_t(601)*media.scale&&
          (bool(edts)||dts==media.duration),"MP4_SAMPLE_OR_DURATION_MISMATCH");
    std::sort(extents.begin(),extents.end());
    for(size_t i=1;i<extents.size();++i)check(extents[i-1].second<=extents[i].first,"MP4_OVERLAPPING_SAMPLES");
    std::vector<int64_t> key_pts,all_pts;
    std::vector<size_t> key_indices;
    for(size_t i=0;i<count;++i){
        const auto& s=out.samples[i];all_pts.push_back(s.pts);
        if(s.key&&!s.discard){
            check(key_pts.empty()||s.pts>key_pts.back(),"MP4_AMBIGUOUS_KEY_PTS");
            key_pts.push_back(s.pts);key_indices.push_back(i);
        }
        if(!s.discard){
            const auto it=std::upper_bound(key_pts.begin(),key_pts.end(),s.pts);
            check(it!=key_pts.begin(),"MP4_NO_BACKWARD_KEY_CANDIDATE");
            out.presentation.push_back({i,key_indices[static_cast<size_t>(it-key_pts.begin()-1)]});
        }
    }
    std::sort(all_pts.begin(),all_pts.end());
    check(std::adjacent_find(all_pts.begin(),all_pts.end())==all_pts.end(),"MP4_DUPLICATE_PTS");
    check(!out.presentation.empty()&&count-out.presentation.size()<=2,"MP4_EDIT_DISCARD_LIMIT");
    std::sort(out.presentation.begin(),out.presentation.end(),[&](const auto& a,const auto& z){
        return out.samples[a.sample].pts<out.samples[z.sample].pts;
    });
    check(out.samples[out.presentation.front().sample].pts==0,"MP4_PRESENTATION_START");
    // stts is the decode delta, not an inferred frame duration. The demux
    // and decoder oracle independently check the actual presentation tail.
    return out;
}

inline Bytes read(std::ifstream& file,uint64_t pos,size_t count,uint64_t& bytes_read){
    check(pos<=uint64_t(std::numeric_limits<std::streamoff>::max()),"MP4_FILE_LIMIT");
    Bytes b(count);
    file.seekg(static_cast<std::streamoff>(pos),std::ios::beg);
    check(bool(file),"MP4_FILE_SEEK");
    file.read(reinterpret_cast<char*>(b.data()),static_cast<std::streamsize>(count));
    check(bool(file)&&file.gcount()==static_cast<std::streamsize>(count),"MP4_FILE_READ");
    bytes_read+=count;
    return b;
}
} // namespace detail

inline Map read_map(const std::filesystem::path& path){
    std::ifstream file(path,std::ios::binary);
    check(bool(file),"MP4_FILE_OPEN");
    file.seekg(0,std::ios::end);
    const auto end=static_cast<std::streamoff>(file.tellg());
    check(end>=0,"MP4_FILE_SIZE");
    const auto file_size=static_cast<uint64_t>(end);
    uint64_t bytes_read=0,pos=0,moov_pos=0,moov_size=0;
    size_t boxes=0;bool ftyp=false;
    std::vector<detail::Range> mdats;
    while(pos<file_size){
        check(++boxes<=max_boxes&&file_size-pos>=8,"MP4_TOP_LEVEL_BOX_LIMIT_OR_TRUNCATED");
        const auto header=detail::read(file,pos,8,bytes_read);
        uint64_t size=detail::u32(header,0,8),h=8;
        const auto kind=detail::type(header,4,8);
        if(size==1){
            check(file_size-pos>=16,"MP4_TRUNCATED_BOX");
            const auto ext=detail::read(file,pos+8,8,bytes_read);
            size=detail::u64(ext,0,8);h=16;
        }else if(size==0){
            check(kind=="mdat","MP4_UNSUPPORTED_ZERO_BOX");
            size=file_size-pos;
        }
        check(size>=h&&size<=file_size-pos,"MP4_BOX_SIZE");
        check(kind!="moof","MP4_FRAGMENTED");
        if(kind=="ftyp"){check(!ftyp,"MP4_DUPLICATE_BOX");ftyp=true;}
        if(kind=="moov"){
            check(!moov_size&&size>h&&size-h<=max_moov_bytes,"MP4_MOOV_SIZE_OR_DUPLICATE");
            moov_pos=pos+h;moov_size=size-h;
        }else if(kind=="mdat"){
            check(mdats.size()<64&&size>h,"MP4_MDAT_LIMIT");
            mdats.emplace_back(pos+h,pos+size);
        }
        pos+=size;
    }
    check(ftyp&&moov_size&&!mdats.empty(),"MP4_REQUIRED_TOP_LEVEL_BOX");
    const auto moov=detail::read(file,moov_pos,static_cast<size_t>(moov_size),bytes_read);
    auto out=detail::parse(moov,mdats,file_size);
    out.metadata_bytes=bytes_read;
    return out;
}
} // namespace probe::mp4
