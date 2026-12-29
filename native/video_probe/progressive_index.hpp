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
        if(ordinal!=rows_.size()||ordinal>=total_)throw std::logic_error("PROGRESSIVE_INDEX_ORDER");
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
            if(ordinal+1==total_){
                double tail=row[0].duration_seconds;
                if(!(std::isfinite(tail)&&tail>0))tail=duration_-elapsed;
                if(!(std::isfinite(tail)&&tail>0))tail=nominal_period_;
                if(elapsed+tail>600.05)throw std::runtime_error("FULL_CLIP_PTS_LIMIT");
                committed[0].duration_seconds=tail;
            }
        }else if(ordinal+1==total_&&!next.covered(duration_))throw std::runtime_error("PROGRESSIVE_INDEX_INCOMPLETE");
        rows_.push_back(committed);timeline_=std::move(next);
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
