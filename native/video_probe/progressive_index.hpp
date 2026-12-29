#pragma once
#include "nstream_timing.hpp"
#include <array>
#include <mutex>
#include <optional>

namespace probe {
// Exactly one producer appends complete decoded frame sets. Readers observe
// only committed contiguous rows. No speculative packet-to-frame mapping.
struct IndexedSample {
    int64_t pts=0;
    double seconds=0;
    uint64_t luma=0;
    double duration_seconds=0;
};
using IndexedRow=std::array<IndexedSample,4>;
class ProgressiveIndex {
    mutable std::mutex mutex_;
    const size_t count_,total_;
    const double duration_,nominal_period_;
    const bool full_clip_;
    NStreamTimeline timeline_;
    bool sealed_=false;
    std::vector<IndexedRow> rows_;
public:
    ProgressiveIndex(const std::vector<double>& rates,size_t total,double duration,bool full_clip=false)
        :count_(rates.size()),total_(total),duration_(duration),nominal_period_(rates.empty()?0:1/rates.front()),full_clip_(full_clip),timeline_(rates,full_clip){
        if(!total||total>18000)throw std::invalid_argument("PROGRESSIVE_INDEX_LIMIT");
        rows_.reserve(total);
    }
    size_t size()const{std::lock_guard<std::mutex> lock(mutex_);return rows_.size();}
    void append(size_t ordinal,const IndexedRow& row){
        std::lock_guard<std::mutex> lock(mutex_);
        if(sealed_||ordinal!=rows_.size()||ordinal>=total_)throw std::logic_error("PROGRESSIVE_INDEX_ORDER");
        std::vector<double> pts;pts.reserve(count_);
        for(size_t i=0;i<count_;++i){
            if(!rows_.empty()&&row[i].pts<=rows_.back()[i].pts)throw std::runtime_error("PROGRESSIVE_NON_MONOTONIC");
            pts.push_back(row[i].seconds);
        }
        // Validation must be transactional, even when a cancelled request
        // races a rejected row. A failed row never changes the verified prefix.
        auto next=timeline_;const auto elapsed=next.accept(pts);
        auto committed=row;
        if(full_clip_){
            if(elapsed>600||row[0].duration_seconds>600)throw std::runtime_error("FULL_CLIP_PTS_LIMIT");
        }else if(ordinal+1==total_&&!next.covered(duration_))throw std::runtime_error("PROGRESSIVE_INDEX_INCOMPLETE");
        rows_.push_back(committed);timeline_=std::move(next);
    }
    // Only call after genuine decoder EOF. The sample table is an upper bound,
    // not a promise that the edit list presents every stored sample.
    size_t seal_full_clip(){
        std::lock_guard<std::mutex> lock(mutex_);
        if(!full_clip_||sealed_)throw std::logic_error("FULL_CLIP_SEAL_STATE");
        if(rows_.empty()||total_-rows_.size()>2)throw std::runtime_error("FULL_CLIP_FRAME_COUNT_MISMATCH");
        const auto elapsed=rows_.back()[0].seconds-rows_.front()[0].seconds;
        double tail=rows_.back()[0].duration_seconds;
        if(rows_.size()!=total_&&!(std::isfinite(tail)&&tail>0))
            throw std::runtime_error("FULL_CLIP_EDIT_DURATION_MISMATCH");
        if(!(std::isfinite(tail)&&tail>0))tail=duration_-elapsed;
        if(!(std::isfinite(tail)&&tail>0))tail=nominal_period_;
        if(elapsed+tail>600.05)throw std::runtime_error("FULL_CLIP_PTS_LIMIT");
        if(rows_.size()!=total_){
            // A small shortfall is only admissible inside the declared edit
            // duration, with 5 ms endpoint rounding tolerance (not a whole frame).
            if(!(std::isfinite(duration_)&&elapsed<duration_&&elapsed+tail<=duration_+.005
                 &&duration_-(elapsed+tail)<=.005))
                throw std::runtime_error("FULL_CLIP_EDIT_DURATION_MISMATCH");
            tail=std::min(tail,duration_-elapsed);
        }
        rows_.back()[0].duration_seconds=tail;sealed_=true;
        return rows_.size();
    }
    IndexedSample at(size_t ordinal,size_t stream)const{
        std::lock_guard<std::mutex> lock(mutex_);
        if(stream>=count_)throw std::out_of_range("PROGRESSIVE_STREAM");
        return rows_.at(ordinal)[stream];
    }
    std::optional<size_t> find(size_t stream,int64_t pts)const{
        std::lock_guard<std::mutex> lock(mutex_);
        if(stream>=count_)throw std::out_of_range("PROGRESSIVE_STREAM");
        const auto it=std::lower_bound(rows_.begin(),rows_.end(),pts,
            [stream](const IndexedRow& row,int64_t value){return row[stream].pts<value;});
        if(it==rows_.end()||(*it)[stream].pts!=pts)return std::nullopt;
        return static_cast<size_t>(it-rows_.begin());
    }
    std::optional<double> relative(size_t ordinal,size_t origin)const{
        std::lock_guard<std::mutex> lock(mutex_);
        if(ordinal>=rows_.size()||origin>=rows_.size())return std::nullopt;
        return rows_[ordinal][0].seconds-rows_[origin][0].seconds;
    }
};
}
