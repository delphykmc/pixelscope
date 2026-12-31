#pragma once
#include "nstream_timing.hpp"
#include <array>
#include <mutex>
#include <optional>

namespace probe {
// A known indexed PTS can be read without proving every preceding ordinal.
// Missing known rows revoke origin evidence; unknown/backwards/duplicates
// are never accepted by this policy. New index extension requires strict
// contiguity and a real origin, even if the wanted PTS is an exact match.
enum class CursorStep { contiguous, indexed_gap, invalid };
inline CursorStep indexed_cursor_step(std::optional<size_t> previous,size_t ordinal,
                                      bool origin_attempt,bool allow_indexed_gap, size_t remaining_gap=1){
    if(previous&&ordinal<=*previous)return CursorStep::invalid;
    const bool gap=previous?ordinal!=*previous+1:origin_attempt&&ordinal!=0;
    const auto missing=previous?ordinal-*previous-1:ordinal;
    return !gap?CursorStep::contiguous:
        allow_indexed_gap&&missing<=remaining_gap?CursorStep::indexed_gap:CursorStep::invalid;
}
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
    const size_t count_,total_,predicted_;
    const double duration_,nominal_period_;
    const bool full_clip_,aligned_count_,ordinal_;
    NStreamTimeline timeline_;
    bool sealed_=false;
    std::vector<IndexedRow> rows_;
public:
    ProgressiveIndex(const std::vector<double>& rates,size_t total,double duration,bool full_clip=false,size_t predicted=0,bool aligned_count=false,bool ordinal=false)
        :count_(rates.size()),total_(total),predicted_(predicted),duration_(duration),nominal_period_(rates.empty()?0:1/rates.front()),full_clip_(full_clip),aligned_count_(aligned_count),ordinal_(ordinal),timeline_(rates,full_clip||ordinal,ordinal){
        if(!total||total>18000||(aligned_count&&(full_clip||count_<2))||(predicted&&(!full_clip||predicted>total||total-predicted>2)))throw std::invalid_argument("PROGRESSIVE_INDEX_LIMIT");
        rows_.reserve(total);
    }
    size_t size()const{std::lock_guard<std::mutex> lock(mutex_);return rows_.size();}
    void append(size_t ordinal,const IndexedRow& row,bool eof_verified=false){
        std::lock_guard<std::mutex> lock(mutex_);
        if(sealed_||ordinal!=rows_.size()||ordinal>=total_||(predicted_&&ordinal>=predicted_))throw std::logic_error("PROGRESSIVE_INDEX_ORDER");
        std::vector<double> pts;pts.reserve(count_);
        for(size_t i=0;i<count_;++i){
            if(!rows_.empty()&&row[i].pts<=rows_.back()[i].pts)throw std::runtime_error("PROGRESSIVE_NON_MONOTONIC");
            if(ordinal_&&!rows_.empty()&&row[i].seconds-rows_.front()[i].seconds>600)
                throw std::runtime_error("PHONE_COMPARISON_PTS_LIMIT");
            pts.push_back(row[i].seconds);
        }
        // Validation must be transactional, even when a cancelled request
        // races a rejected row. A failed row never changes the verified prefix.
        auto next=timeline_;const auto elapsed=next.accept(pts);
        auto committed=row;
        const bool final=predicted_&&ordinal+1==predicted_;
        if((final||(ordinal_&&ordinal+1==total_))!=eof_verified)throw std::runtime_error("FULL_CLIP_EOF_UNVERIFIED");
        if(full_clip_){
            if(elapsed>600||row[0].duration_seconds>600)throw std::runtime_error("FULL_CLIP_PTS_LIMIT");
                    // Aligned positive ranges are counted in verified CFR rows. A
            // shifted millisecond PTS origin can round the final extent shorter
            // than the old prefix coverage tolerance without losing any row.
        }else if(!ordinal_&&!aligned_count_&&ordinal+1==total_&&!next.covered(duration_))throw std::runtime_error("PROGRESSIVE_INDEX_INCOMPLETE");
        if(final){
            const auto first=rows_.empty()?row[0].seconds:rows_.front()[0].seconds;
            committed[0].duration_seconds=validated_tail(ordinal+1,row[0].seconds-first,row[0].duration_seconds);
        }
        rows_.push_back(committed);timeline_=std::move(next);sealed_=final||(ordinal_&&ordinal+1==total_);
    }
    // Only call after genuine decoder EOF. The sample table is an upper bound,
    // not a promise that the edit list presents every stored sample.
    size_t seal_full_clip(){
        std::lock_guard<std::mutex> lock(mutex_);
        if(!full_clip_||sealed_)throw std::logic_error("FULL_CLIP_SEAL_STATE");
        if(rows_.empty())throw std::runtime_error("FULL_CLIP_FRAME_COUNT_MISMATCH");
        const auto elapsed=rows_.back()[0].seconds-rows_.front()[0].seconds;
        rows_.back()[0].duration_seconds=validated_tail(rows_.size(),elapsed,rows_.back()[0].duration_seconds);
        sealed_=true;return rows_.size();
    }
private:
    double validated_tail(size_t count,double elapsed,double tail)const{
        if(count>total_||total_-count>2||(predicted_&&count!=predicted_))
            throw std::runtime_error("FULL_CLIP_FRAME_COUNT_MISMATCH");
        if(count!=total_&&!(std::isfinite(tail)&&tail>0))
            throw std::runtime_error("FULL_CLIP_EDIT_DURATION_MISMATCH");
        if(!(std::isfinite(tail)&&tail>0))tail=duration_-elapsed;
        if(!(std::isfinite(tail)&&tail>0))tail=nominal_period_;
        if(elapsed+tail>600.05)throw std::runtime_error("FULL_CLIP_PTS_LIMIT");
        if(count!=total_){
            if(!(std::isfinite(duration_)&&elapsed<duration_&&elapsed+tail<=duration_+.005
                 &&duration_-(elapsed+tail)<=.005))
                throw std::runtime_error("FULL_CLIP_EDIT_DURATION_MISMATCH");
            tail=std::min(tail,duration_-elapsed);
        }
        return tail;
    }
public:
    // A candidate must obey exactly the same final extent contract as the
    // authoritative decoder, even if its preceding rows are still sparse.
    double local_final_tail(size_t ordinal,const IndexedSample& sample)const{
        std::lock_guard<std::mutex> lock(mutex_);
        if(!full_clip_||rows_.empty()||ordinal+1!=(predicted_?predicted_:total_))
            throw std::logic_error("LOCAL_FINAL_TAIL_SCOPE");
        return validated_tail(ordinal+1,sample.seconds-rows_.front()[0].seconds,sample.duration_seconds);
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
