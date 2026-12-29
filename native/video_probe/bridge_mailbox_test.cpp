#include "bridge_mailbox.hpp"
#include <iostream>
#include <stdexcept>
struct Command{uint64_t id=0;uint32_t kind=0;uint64_t ordinal=0;};
using pixelscope::video::BridgeMailbox;
static void check(bool b){if(!b)throw std::runtime_error("bridge mailbox contract");}
int main(){
    BridgeMailbox<Command> q;uint64_t a=0,b=0,c=0;pv_completion done{};
    check(q.submit({0,PV_CMD_OPEN,0},a)==PV_OK);
    check(q.submit({0,PV_CMD_SEEK,1},b)==PV_OK);
    check(q.submit({0,PV_CMD_SEEK,2},c)==PV_OK&&q.pending()==2&&q.outstanding()==3);
    check(q.poll(done)&&done.request_id==b&&done.outcome==PV_DONE_SUPERSEDED);
    auto open=q.take();check(open&&open->id==a);q.complete(PV_DONE_OK);
    auto seek=q.take();check(seek&&seek->id==c&&seek->ordinal==2);q.complete(PV_DONE_OK);
    check(q.poll(done)&&done.request_id==a);check(q.poll(done)&&done.request_id==c);check(!q.outstanding());
    for(unsigned i=0;i<PV_OUTSTANDING_CAPACITY;++i){
        check(q.submit({0,PV_CMD_PLAY,0},a)==PV_OK);check(q.take().has_value());q.complete(PV_DONE_OK);
    }
    check(q.submit({0,PV_CMD_STOP,0},a)==PV_BUSY);
    while(q.poll(done)){}check(!q.outstanding());
    for(unsigned i=0;i<PV_COMMAND_CAPACITY;++i)check(q.submit({0,PV_CMD_STOP,0},a)==PV_OK);
    check(q.submit({0,PV_CMD_CLOSE,0},a)==PV_BUSY);
    check(q.take().has_value());q.shutdown();check(q.closing()&&q.pending()==0);
    check(q.submit({0,PV_CMD_PLAY,0},a)==PV_SHUTTING_DOWN);q.complete(PV_DONE_OK);
    unsigned n=0;while(q.poll(done))++n;check(n==PV_COMMAND_CAPACITY&&!q.outstanding());
    std::cout<<"bounded bridge command/completion contract PASS\n";
}
