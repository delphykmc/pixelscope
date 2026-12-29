#pragma once
#include <chrono>
#include <condition_variable>
#include <cstddef>
#include <deque>
#include <mutex>
#include <stdexcept>
#include <utility>

namespace probe {
// Single producer, single consumer. Producer reserves space BEFORE decoding.
// finish drains FIFO; cancel discards pending values and wakes both sides.
template<class T> class BoundedQueue {
    const std::size_t capacity_;
    mutable std::mutex mutex_;
    std::condition_variable changed_;
    std::deque<T> items_;
    bool finished_=false, cancelled_=false;
    std::size_t peak_=0;
public:
    enum class Pop { item, timeout, end };
    explicit BoundedQueue(std::size_t capacity):capacity_(capacity) {
        if(capacity==0||capacity>3)throw std::invalid_argument("queue capacity");
    }
    bool wait_space(bool& blocked) {
        std::unique_lock<std::mutex> lock(mutex_);
        blocked=items_.size()>=capacity_&&!cancelled_&&!finished_;
        changed_.wait(lock,[&]{return cancelled_||finished_||items_.size()<capacity_;});
        return !cancelled_&&!finished_;
    }
    bool push(T value) {
        std::lock_guard<std::mutex> lock(mutex_);
        if(cancelled_||finished_)return false;
        if(items_.size()>=capacity_)throw std::logic_error("queue overflow");
        items_.push_back(std::move(value));
        if(items_.size()>peak_)peak_=items_.size();
        changed_.notify_all();
        return true;
    }
    bool prefilled_for(std::chrono::milliseconds timeout) {
        std::unique_lock<std::mutex> lock(mutex_);
        return changed_.wait_for(lock,timeout,[&]{return cancelled_||finished_||items_.size()==capacity_;});
    }
    Pop pop_for(T& value,std::chrono::milliseconds timeout) {
        std::unique_lock<std::mutex> lock(mutex_);
        if(!changed_.wait_for(lock,timeout,[&]{return cancelled_||finished_||!items_.empty();}))return Pop::timeout;
        if(cancelled_||items_.empty())return Pop::end;
        value=std::move(items_.front());items_.pop_front();changed_.notify_all();
        return Pop::item;
    }
    void finish(){std::lock_guard<std::mutex> lock(mutex_);finished_=true;changed_.notify_all();}
    void cancel(){
        std::deque<T> abandoned;
        {std::lock_guard<std::mutex> lock(mutex_);cancelled_=true;items_.swap(abandoned);changed_.notify_all();}
    }
    std::size_t peak() const {std::lock_guard<std::mutex> lock(mutex_);return peak_;}
    bool empty() const {std::lock_guard<std::mutex> lock(mutex_);return items_.empty();}
};
}
