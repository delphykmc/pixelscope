#include "navigation_state.hpp"
#include <chrono>
#include <future>
#include <iostream>
#include <memory>
#include <thread>
using namespace std::chrono_literals;
static void check(bool v){if(!v)throw std::runtime_error("navigation contract failed");}
int main(){
    probe::FrameIndex index;index.append(-90);index.append(910);index.append(1911);
    check(index.at(1)==910&&index.find(-90)==0&&index.find(1911)==2&&!index.find(911));
    bool rejected=false;try{index.append(1911);}catch(const std::runtime_error&){rejected=true;}check(rejected);
    probe::NavigationMailbox<std::unique_ptr<int>> box;
    const auto a=box.submit(10);auto req=box.take();check(req&&req->ordinal==10&&req->generation==a);
    const auto b=box.submit(20);const auto c=box.submit(30);
    check(!box.current(a)&&!box.current(b)&&box.current(c));
    check(!box.publish(a,std::make_unique<int>(10)));check(!box.poll());
    req=box.take();check(req&&req->ordinal==30);
    check(box.publish(c,std::make_unique<int>(30)));auto value=box.poll();check(value&&**value==30);
    const auto d=box.submit(40);check(box.publish(d,std::make_unique<int>(40)));box.cancel();check(!box.poll()&&!box.current(d));
    auto worker=std::async(std::launch::async,[&]{return box.take();});box.stop();
    check(worker.wait_for(2s)==std::future_status::ready&&!worker.get());
    std::cout<<"navigation generation/index contract PASS\n";
}
