#pragma once
#include "mp4_sample_table.hpp"

namespace probe::mp4 {
// A candidate is a per-request packet/frame consistency proof, not an
// authoritative presentation index. No shared mutable index state.
class CandidateGuard {
    const Map& map_;
    size_t target_;
    const size_t anchor_;
    size_t limit_;
    size_t packets_=0;
    std::optional<size_t> next_packet_, first_packet_, previous_;
public:
    CandidateGuard(const Map& map,size_t target,size_t cap=256)
        :map_(map),target_(target),anchor_(map.presentation.at(target).key_candidate),
         limit_(std::min(cap,std::min(size_t{256},map.presentation.at(target).sample-anchor_+33))){
        check(cap>0&&map.presentation.at(target).sample-anchor_<limit_,"COLD_GOP_BUDGET");
    }
    size_t packets()const{return packets_;}
    bool can_advance(size_t target)const{
        return previous_&&*previous_==target_&&target==target_+1&&target<map_.presentation.size();
    }
    // Keep the packet cursor and proof of consecutive presentation output.
    // Only an adjacent successor may extend the same exact decoder run;
    // each step has a fresh bounded packet allowance, never an unbounded scan.
    void advance(size_t target,size_t cap=256){
        check(can_advance(target)&&cap>0&&cap<=256,"COLD_CONTINUATION_SCOPE");
        target_=target;
        limit_=std::min(map_.samples.size(),packets_+cap);
    }
    int64_t anchor_dts()const{return map_.samples.at(anchor_).dts;}
    void packet(int64_t pts,int64_t dts,int64_t pos,int size,bool key,bool discard,bool corrupt){
        check(!corrupt,"COLD_CORRUPT_PACKET");
        check(packets_<limit_,"COLD_PACKET_BUDGET");
        if(!next_packet_){
            const auto it=std::lower_bound(map_.samples.begin(),map_.samples.end(),dts,
                [](const Sample& s,int64_t v){return s.dts<v;});
            check(it!=map_.samples.end()&&it->dts==dts,"COLD_UNINDEXED_PACKET");
            next_packet_=static_cast<size_t>(it-map_.samples.begin());
            check(*next_packet_<=anchor_,"COLD_AFTER_ANCHOR");
            first_packet_=next_packet_;
        }
        check(*next_packet_<map_.samples.size(),"COLD_EXTRA_PACKET");
        const auto& s=map_.samples[*next_packet_];
        check(pts==s.pts&&dts==s.dts&&pos>=0&&uint64_t(pos)==s.offset&&size>0&&
              uint32_t(size)==s.size&&key==s.key&&discard==s.discard,"COLD_PACKET_MISMATCH");
        ++packets_;++*next_packet_;
    }
    bool frame(int64_t pts){
        check(packets_>0,"COLD_STALE_FRAME_BEFORE_PACKET");
        const auto it=std::lower_bound(map_.presentation.begin(),map_.presentation.end(),pts,
            [&](const Presentation& p,int64_t v){return map_.samples[p.sample].pts<v;});
        check(it!=map_.presentation.end()&&map_.samples[it->sample].pts==pts,"COLD_UNINDEXED_FRAME");
        check(first_packet_&&next_packet_&&it->sample>=*first_packet_&&it->sample<*next_packet_,"COLD_FRAME_PACKET_UNSUBMITTED");
        const auto ordinal=static_cast<size_t>(it-map_.presentation.begin());
        check(ordinal<=target_&&(!previous_||ordinal==*previous_+1),"COLD_DISCONTINUITY");
        previous_=ordinal;return ordinal==target_;
    }
};
}
