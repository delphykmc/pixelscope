#pragma once
#include "progressive_index.hpp"

namespace probe {
// Sparse evidence from a bounded actual decoder run. Never used as the
// authoritative contiguous index; no frame surfaces retained here.
class LocalProofIndex{
    mutable std::mutex mutex_;
    std::vector<std::optional<IndexedRow>> rows_;
    const size_t streams_;
    size_t count_=0;
    static bool same(const IndexedSample& a,const IndexedSample& b){
        return a.pts==b.pts&&a.luma==b.luma&&a.seconds==b.seconds&&a.duration_seconds==b.duration_seconds;
    }
public:
    explicit LocalProofIndex(size_t count,size_t streams=1):rows_(count),streams_(streams){
        if(!count||count>18000||!streams||streams>4)throw std::invalid_argument("LOCAL_PROOF_LIMIT");
    }
    void put_row(size_t ordinal,const IndexedRow& sample){
        for(size_t i=0;i<streams_;++i)
            if(!std::isfinite(sample[i].seconds))throw std::runtime_error("LOCAL_PROOF_PTS");
        std::lock_guard<std::mutex> lock(mutex_);
        auto& row=rows_.at(ordinal);
        if(row)for(size_t i=0;i<streams_;++i)
            if(!same((*row)[i],sample[i]))throw std::runtime_error("LOCAL_PROOF_CONFLICT");
        if(!row)++count_;
        row=sample;
    }
    void put(size_t ordinal,const IndexedSample& sample){IndexedRow row{};row[0]=sample;put_row(ordinal,row);}
    std::optional<IndexedRow> get_row(size_t ordinal)const{
        std::lock_guard<std::mutex> lock(mutex_);
        return ordinal<rows_.size()?rows_[ordinal]:std::nullopt;
    }
    std::optional<IndexedSample> get(size_t ordinal)const{
        auto row=get_row(ordinal);return row?std::optional<IndexedSample>((*row)[0]):std::nullopt;
    }
    // Complete comparison sets are checked atomically, before global append.
    void check_global_row(size_t ordinal,const IndexedRow& global)const{
        std::lock_guard<std::mutex> lock(mutex_);
        const auto& row=rows_.at(ordinal);
        if(row)for(size_t i=0;i<streams_;++i)
            if(!same((*row)[i],global[i]))throw std::runtime_error("LOCAL_PROOF_GLOBAL_MISMATCH");
    }
    void check_global(size_t ordinal,const IndexedSample& sample){IndexedRow row{};row[0]=sample;check_global_row(ordinal,row);}
    void retire(size_t ordinal){
        std::lock_guard<std::mutex> lock(mutex_);
        auto& row=rows_.at(ordinal);
        if(row){row.reset();--count_;}
    }
    size_t size()const{std::lock_guard<std::mutex> lock(mutex_);return count_;}
};
}
