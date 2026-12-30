#pragma once
#include <algorithm>
#include <condition_variable>
#include <cstdint>
#include <mutex>
#include <optional>
#include <stdexcept>
#include <utility>
#include <vector>

namespace probe {
struct NavRequest { uint64_t generation=0; size_t ordinal=0; bool paced=false; };
// A single producer/consumer mailbox: one pending request, one result, no
// unbounded backlog. Cancellation is cooperative; publication is generation gated.
template<class Result> class NavigationMailbox {
    mutable std::mutex mutex_;
    std::condition_variable changed_;
    uint64_t generation_=0;
    bool stopped_=false;
    std::optional<NavRequest> pending_;
    std::optional<Result> result_;
public:
    uint64_t submit(size_t ordinal) {
        std::lock_guard<std::mutex> lock(mutex_);
        if(stopped_)throw std::logic_error("navigation stopped");
        ++generation_;pending_=NavRequest{generation_,ordinal};result_.reset();
        changed_.notify_all();return generation_;
    }
    void cancel(){
        std::lock_guard<std::mutex> lock(mutex_);
        ++generation_;pending_.reset();result_.reset();changed_.notify_all();
    }
    void stop(){
        std::lock_guard<std::mutex> lock(mutex_);
        stopped_=true;++generation_;pending_.reset();result_.reset();changed_.notify_all();
    }
    bool current(uint64_t generation) const {
        std::lock_guard<std::mutex> lock(mutex_);
        return !stopped_&&generation==generation_;
    }
    std::optional<NavRequest> take(){
        std::unique_lock<std::mutex> lock(mutex_);
        changed_.wait(lock,[&]{return stopped_||pending_.has_value();});
        if(stopped_)return std::nullopt;
        auto request=pending_;pending_.reset();return request;
    }
    bool publish(uint64_t generation,Result value){
        std::lock_guard<std::mutex> lock(mutex_);
        if(stopped_||generation_!=generation)return false;
        result_=std::move(value);return true;
    }
    std::optional<Result> poll(){
        std::lock_guard<std::mutex> lock(mutex_);
        auto result=std::move(result_);result_.reset();return result;
    }
};
// Actual decoded timestamps, not nominal frame-rate estimates.
class FrameIndex {
    std::vector<int64_t> pts_;
public:
    void append(int64_t pts){
        if(!pts_.empty()&&pts<=pts_.back())throw std::runtime_error("NAV_INDEX_NON_MONOTONIC");
        pts_.push_back(pts);
    }
    size_t size() const {return pts_.size();}
    int64_t at(size_t n) const {return pts_.at(n);}
    std::optional<size_t> find(int64_t pts) const {
        const auto it=std::lower_bound(pts_.begin(),pts_.end(),pts);
        if(it==pts_.end()||*it!=pts)return std::nullopt;
        return static_cast<size_t>(it-pts_.begin());
    }
};
}
