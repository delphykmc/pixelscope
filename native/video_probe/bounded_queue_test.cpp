#include "bounded_queue.hpp"
#include <future>
#include <iostream>
#include <memory>
#include <thread>
using namespace std::chrono_literals;
static void check(bool value){if(!value)throw std::runtime_error("queue contract failed");}
int main(){
    using Q=probe::BoundedQueue<std::unique_ptr<int>>;
    for(unsigned depth=1;depth<=3;++depth){
        Q q(depth);
        auto producer=std::async(std::launch::async,[&]{
            for(int i=0;i<1000;++i){bool blocked=false;check(q.wait_space(blocked));check(q.push(std::make_unique<int>(i)));}
            q.finish();
        });
        check(q.prefilled_for(2s));
        for(int i=0;i<1000;++i){std::unique_ptr<int> v;check(q.pop_for(v,2s)==Q::Pop::item);check(v&&*v==i);}
        std::unique_ptr<int> v;check(q.pop_for(v,2s)==Q::Pop::end);producer.get();check(q.peak()==depth);
    }
    {
        Q q(1);check(q.push(std::make_unique<int>(7)));
        auto producer=std::async(std::launch::async,[&]{bool blocked=false;return q.wait_space(blocked);});
        q.cancel();check(producer.wait_for(2s)==std::future_status::ready);check(!producer.get());
        std::unique_ptr<int> v;check(q.pop_for(v,2s)==Q::Pop::end);check(!q.push(std::make_unique<int>(8)));
    }
    {
        Q q(2);std::unique_ptr<int> v;check(q.pop_for(v,1ms)==Q::Pop::timeout);
        auto consumer=std::async(std::launch::async,[&]{std::unique_ptr<int> x;return q.pop_for(x,2s);});
        q.finish();check(consumer.get()==Q::Pop::end);
    }
    {
        Q q(2);check(q.push(std::make_unique<int>(1)));q.finish();
        check(q.prefilled_for(1ms));std::unique_ptr<int> v;
        check(q.pop_for(v,1ms)==Q::Pop::item&&*v==1);check(q.pop_for(v,1ms)==Q::Pop::end);
    }
    std::cout<<"bounded queue FIFO/cancel/drain contract PASS\n";
}
