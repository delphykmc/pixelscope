#include "session_state.hpp"
#include <chrono>
#include <future>
#include <iostream>
using namespace std::chrono_literals;
static void check(bool v){if(!v)throw std::runtime_error("session contract");}
int main(){
    probe::SessionQueue<int> q(2);
    auto a=q.start(10,15);auto req=q.take();check(req&&req->ordinal==10&&req->generation==a);
    check(q.publish(a,10));req=q.take();check(req->ordinal==11);check(q.publish(a,11));check(q.size()==2);
    auto blocked=std::async(std::launch::async,[&]{return q.take();});
    check(blocked.wait_for(20ms)==std::future_status::timeout);
    auto b=q.start(2,2);req=blocked.get();check(req->ordinal==2&&req->generation==b&&!q.current(a)&&q.size()==0);
    q.cancel();check(!q.publish(b,2));check(!q.poll());
    auto c=q.start(20,22);req=q.take();check(req->ordinal==20);check(q.publish(c,20));check(q.poll()==20);
    req=q.take();check(req->ordinal==21);check(q.publish(c,21,true));check(q.poll()==21);
    auto waiting=std::async(std::launch::async,[&]{return q.take();});
    q.stop();check(waiting.wait_for(2s)==std::future_status::ready&&!waiting.get());check(q.peak()==2);
    // Idle has no result reservation. A newly admitted foreground request
    // preempts idle by generation and always obtains the normal reservation.
    probe::SessionQueue<int> warm(2);
    auto w=warm.start(0,0);auto work=warm.take_work(1);
    check(work&&!work->idle&&work->request.ordinal==0);
    check(warm.publish(w,0));check(warm.poll()==0);
    warm.enable_idle(0ms);work=warm.take_work(1);
    check(work&&work->idle&&work->request.ordinal==1&&warm.size()==0);
    auto newer=warm.start(99,99,true);check(!warm.current(work->request.generation));
    work=warm.take_work(2);
    check(work&&!work->idle&&work->request.generation==newer&&work->request.ordinal==99&&work->request.paced);
    check(warm.publish(newer,99));check(warm.poll()==99);
    warm.enable_idle(0ms);work=warm.take_work(3);check(work&&work->idle);
    warm.cancel();check(!warm.current(work->request.generation));
    auto pending=std::async(std::launch::async,[&]{return warm.take_work(4);});
    check(pending.wait_for(20ms)==std::future_status::timeout);
    warm.stop();check(pending.wait_for(2s)==std::future_status::ready&&!pending.get());
    // A preview requests a cap at its ordinal, not a second presentation.
    // A foreground command still bypasses the idle cap.
    probe::SessionQueue<int> parked(2);
    parked.enable_idle(0ms,10);
    work=parked.take_work(9);check(work&&work->idle&&work->request.ordinal==9);
    auto at_cap=std::async(std::launch::async,[&]{return parked.take_work(10);});
    check(at_cap.wait_for(20ms)==std::future_status::timeout);
    auto active=parked.start(10,10,true);work=at_cap.get();
    check(work&&!work->idle&&work->request.generation==active&&work->request.ordinal==10);
    check(parked.publish(active,10));check(parked.poll()==10);
    parked.enable_idle(0ms);work=parked.take_work(11);
    check(work&&work->idle&&work->request.ordinal==11);parked.stop();
    // Cooperative indexing only consumes spare full-queue capacity, one
    // contiguous origin row per local foreground result, never a result slot.
    probe::SessionQueue<int> mixed(2);
    auto m=mixed.start(100,110,true,true);
    work=mixed.take_work(1);check(work&&!work->idle&&work->request.ordinal==100);
    check(mixed.publish(m,100,false,true));
    work=mixed.take_work(1);check(work&&!work->idle&&work->request.ordinal==101);
    check(mixed.publish(m,101,false,true));
    work=mixed.take_work(1);check(work&&work->idle&&work->during_play&&work->request.ordinal==1&&mixed.size()==2);
    auto no_credit=std::async(std::launch::async,[&]{return mixed.take_work(2);});
    check(no_credit.wait_for(20ms)==std::future_status::timeout);
    check(mixed.poll()==100);
    work=no_credit.get();check(work&&!work->idle&&work->request.ordinal==102);
    check(mixed.publish(m,102,false,true));
    // The prefix must not cross into queued foreground frames.
    auto fence=std::async(std::launch::async,[&]{return mixed.take_work(101);});
    check(fence.wait_for(20ms)==std::future_status::timeout);
    check(mixed.poll()==101);
    work=fence.get();check(work&&!work->idle&&work->request.ordinal==103);
    check(mixed.publish(m,103,false,true));
    work=mixed.take_work(2);check(work&&work->idle&&work->during_play);
    auto replaced=mixed.start(7,7);
    check(!mixed.current(work->request.generation)&&mixed.size()==0);
    work=mixed.take_work(3);
    check(work&&!work->idle&&work->request.ordinal==7&&work->request.generation==replaced);
    check(mixed.publish(replaced,7));check(mixed.poll()==7);mixed.stop();
    // Normal paced playback, even with the opt-in enabled, cannot earn
    // spare index work without a locally proven result.
    probe::SessionQueue<int> normal(2);
    auto ng=normal.start(50,60,true,true);
    work=normal.take_work(1);check(work&&!work->idle);check(normal.publish(ng,50));
    work=normal.take_work(1);check(work&&!work->idle);check(normal.publish(ng,51));
    auto no_proof=std::async(std::launch::async,[&]{return normal.take_work(1);});
    check(no_proof.wait_for(20ms)==std::future_status::timeout);
    normal.stop();check(!no_proof.get());
    probe::FrameCache<int> cache(2,100);
    cache.put(1,40,std::make_shared<int>(1));cache.put(2,40,std::make_shared<int>(2));
    check(cache.get(1)&&*cache.get(1)==1&&cache.peak_bytes()==80);
    cache.put(3,40,std::make_shared<int>(3));check(!cache.get(1)&&cache.get(2)&&cache.get(3));
    cache.put(4,70,std::make_shared<int>(4));check(!cache.get(2)&&!cache.get(3)&&cache.get(4)&&cache.peak_bytes()==80);
    cache.put(5,101,std::make_shared<int>(5));check(!cache.get(5)&&cache.get(4));
    probe::FrameCache<int> none(2,0);none.put(1,1,std::make_shared<int>(1));check(!none.get(1)&&none.peak_bytes()==0);
    std::cout<<"session FIFO/generation/budget contract PASS\n";
}
