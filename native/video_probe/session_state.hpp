#pragma once
#include "navigation_state.hpp"
#include <deque>
#include <memory>

namespace probe {
// One decode owner, bounded FIFO, generation changes invalidate both pending
// work and queued results. Reserve capacity before decoding; no producer
// can enqueue a second set while an earlier reservation remains outstanding.
template<class Result> class SessionQueue {
    const size_t capacity_;
    mutable std::mutex mutex_;
    std::condition_variable changed_;
    uint64_t generation_=0;
    bool stopped_=false, active_=false, reserved_=false,failed_=false;
    size_t next_=0,last_=0,peak_=0;
    uint64_t full_waits_=0;
    std::deque<Result> results_;
public:
    explicit SessionQueue(size_t capacity):capacity_(capacity) {
        if(!capacity||capacity>2)throw std::invalid_argument("session queue depth");
    }
    uint64_t start(size_t first,size_t last){
        if(first>last)throw std::invalid_argument("session range");
        std::lock_guard<std::mutex> lock(mutex_);
        if(stopped_)throw std::logic_error("session stopped");
        ++generation_;next_=first;last_=last;active_=true;failed_=false;results_.clear();
        changed_.notify_all();return generation_;
    }
    uint64_t cancel(){std::lock_guard<std::mutex> lock(mutex_);++generation_;active_=false;results_.clear();changed_.notify_all();return generation_;}
    void stop(){std::lock_guard<std::mutex> lock(mutex_);stopped_=true;++generation_;active_=false;results_.clear();changed_.notify_all();}
    bool current(uint64_t g)const{std::lock_guard<std::mutex> lock(mutex_);return !stopped_&&g==generation_;}
    std::optional<NavRequest> take(){
        std::unique_lock<std::mutex> lock(mutex_);
        if(reserved_)throw std::logic_error("outstanding session reservation");
        if(active_&&results_.size()>=capacity_)++full_waits_;
        changed_.wait(lock,[&]{return stopped_||(active_&&results_.size()<capacity_);});
        if(stopped_)return std::nullopt;
        const NavRequest request{generation_,next_};
        if(next_==last_)active_=false;else ++next_;
        reserved_=true;return request;
    }
    bool publish(uint64_t g,Result value,bool failed=false){
        std::lock_guard<std::mutex> lock(mutex_);
        if(!reserved_)throw std::logic_error("session result without reservation");
        reserved_=false;
        if(stopped_||g!=generation_) {changed_.notify_all();return false;}
        if(results_.size()>=capacity_)throw std::logic_error("session queue overflow");
        if(failed){active_=false;failed_=true;}
        results_.push_back(std::move(value));peak_=std::max(peak_,results_.size());
        changed_.notify_all();return true;
    }
    void abandon(){std::lock_guard<std::mutex> lock(mutex_);reserved_=false;changed_.notify_all();}
    std::optional<Result> poll(){
        std::lock_guard<std::mutex> lock(mutex_);
        if(results_.empty())return std::nullopt;
        auto value=std::move(results_.front());results_.pop_front();changed_.notify_all();return value;
    }
    bool failed()const{std::lock_guard<std::mutex> lock(mutex_);return failed_;}
    size_t size()const{std::lock_guard<std::mutex> lock(mutex_);return results_.size();}
    size_t peak()const{std::lock_guard<std::mutex> lock(mutex_);return peak_;}
    uint64_t full_waits()const{std::lock_guard<std::mutex> lock(mutex_);return full_waits_;}
};

// Only accepted, immutable complete sets enter the cache. Budget is the
// estimated bytes of retained extra surfaces, not process-wide VRAM.
template<class T> class FrameCache {
    struct Entry{size_t ordinal;uint64_t bytes;std::shared_ptr<const T> value;};
    const size_t limit_;const uint64_t budget_;
    mutable std::mutex mutex_;
    std::deque<Entry> entries_;
    uint64_t bytes_=0,peak_=0,evictions_=0;
public:
    FrameCache(size_t limit,uint64_t budget):limit_(limit),budget_(budget){}
    std::shared_ptr<const T> get(size_t ordinal)const{
        std::lock_guard<std::mutex> lock(mutex_);
        for(const auto& e:entries_)if(e.ordinal==ordinal)return e.value;
        return {};
    }
    void put(size_t ordinal,uint64_t bytes,std::shared_ptr<const T> value){
        if(!limit_||!bytes||bytes>budget_||!value)return;
        std::lock_guard<std::mutex> lock(mutex_);
        for(auto i=entries_.begin();i!=entries_.end();++i)if(i->ordinal==ordinal){
            bytes_-=i->bytes;entries_.erase(i);break;
        }
        while(!entries_.empty()&&(entries_.size()>=limit_||bytes>budget_-bytes_)){
            bytes_-=entries_.front().bytes;entries_.pop_front();++evictions_;
        }
        entries_.push_back({ordinal,bytes,std::move(value)});bytes_+=bytes;peak_=std::max(peak_,bytes_);
    }
    void clear(){std::lock_guard<std::mutex> lock(mutex_);entries_.clear();bytes_=0;}
    uint64_t peak_bytes()const{std::lock_guard<std::mutex> lock(mutex_);return peak_;}
    uint64_t evictions()const{std::lock_guard<std::mutex> lock(mutex_);return evictions_;}
};
}
