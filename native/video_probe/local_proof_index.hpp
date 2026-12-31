#pragma once
#include "progressive_index.hpp"

namespace probe {
// Sparse evidence from a bounded actual decoder run. Never used as the
// authoritative contiguous index; no frame surfaces retained here.
class LocalProofIndex{
    mutable std::mutex mutex_;
    std::vector<std::optional<IndexedSample>> rows_;
    size_t count_=0;
    static bool same(const IndexedSample& a,const IndexedSample& b){
        return a.pts==b.pts&&a.luma==b.luma&&a.seconds==b.seconds&&a.duration_seconds==b.duration_seconds;
    }
public:
    explicit LocalProofIndex(size_t count):rows_(count){
        if(!count||count>18000)throw std::invalid_argument("LOCAL_PROOF_LIMIT");
    }
    void put(size_t ordinal,const IndexedSample& sample){
        if(!std::isfinite(sample.seconds))throw std::runtime_error("LOCAL_PROOF_PTS");
        std::lock_guard<std::mutex> lock(mutex_);
        auto& row=rows_.at(ordinal);
        if(row&&!same(*row,sample))throw std::runtime_error("LOCAL_PROOF_CONFLICT");
        if(!row)++count_;
        row=sample;
    }
    std::optional<IndexedSample> get(size_t ordinal)const{
        std::lock_guard<std::mutex> lock(mutex_);
        return ordinal<rows_.size()?rows_[ordinal]:std::nullopt;
    }
    // Commit to global index first, then erase the sparse evidence to avoid
    // exposing a window in which neither proof can supply the timestamp.
    void check_global(size_t ordinal,const IndexedSample& global)const{
        std::lock_guard<std::mutex> lock(mutex_);
        const auto& row=rows_.at(ordinal);
        if(row&&!same(*row,global))throw std::runtime_error("LOCAL_PROOF_GLOBAL_MISMATCH");
    }
    void retire(size_t ordinal){
        std::lock_guard<std::mutex> lock(mutex_);
        auto& row=rows_.at(ordinal);
        if(row){row.reset();--count_;}
    }
    size_t size()const{std::lock_guard<std::mutex> lock(mutex_);return count_;}
};
}
