#include "cold_seek_candidate.hpp"
#include <iostream>
using namespace probe::mp4;
static void require(bool v){if(!v)throw std::runtime_error("COLD_TEST_FAILED");}
template<class F>void rejected(F f,const char* reason){
    try{f();}catch(const std::runtime_error& e){require(std::string(e.what())==reason);return;}
    throw std::runtime_error("COLD_TEST_EXPECTED_REJECTION");
}
int main(){
    try{
        Map m;m.samples={{0,0,1,10,100,true,false},{2,1,1,10,110,false,false},
                         {1,2,1,10,120,false,false},{3,3,1,10,130,true,false}};
        m.presentation={{0,0},{2,0},{1,0},{3,3}};
        auto packet=[&](CandidateGuard& g,size_t i){
            const auto& s=m.samples.at(i);g.packet(s.pts,s.dts,static_cast<int64_t>(s.offset),
                static_cast<int>(s.size),s.key,s.discard,false);
        };
        CandidateGuard good(m,2);
        rejected([&]{good.frame(0);},"COLD_STALE_FRAME_BEFORE_PACKET");
        packet(good,0);packet(good,1);packet(good,2);
        require(!good.frame(0)&&!good.frame(1)&&good.frame(2)&&good.packets()==3);
        check(good.can_advance(3)&&!good.can_advance(1),"COLD_TEST_CONTINUATION");
        rejected([&]{good.advance(1);},"COLD_CONTINUATION_SCOPE");
        good.advance(3,1);packet(good,3);
        require(good.frame(3)&&good.packets()==4&&!good.can_advance(4));
        CandidateGuard buffered(m,1);
        packet(buffered,0);packet(buffered,1);packet(buffered,2);
        require(!buffered.frame(0)&&buffered.frame(1));
        buffered.advance(2,1);require(buffered.frame(2)&&buffered.packets()==3);
        CandidateGuard pending(m,2);packet(pending,0);
        rejected([&]{pending.frame(1);},"COLD_FRAME_PACKET_UNSUBMITTED");
        CandidateGuard gap(m,2);packet(gap,0);packet(gap,1);packet(gap,2);gap.frame(0);
        rejected([&]{gap.frame(2);},"COLD_DISCONTINUITY");
        CandidateGuard wrong(m,2);
        rejected([&]{wrong.packet(0,0,101,10,true,false,false);},"COLD_PACKET_MISMATCH");
        CandidateGuard after(m,2);rejected([&]{packet(after,3);},"COLD_AFTER_ANCHOR");
        CandidateGuard capped(m,0,1);packet(capped,0);
        rejected([&]{packet(capped,1);},"COLD_PACKET_BUDGET");
        rejected([&]{CandidateGuard too_far(m,2,1);},"COLD_GOP_BUDGET");
        std::cout<<"cold candidate packet/PTS/budget contract PASS\n";return 0;
    }catch(const std::exception& e){std::cerr<<e.what()<<'\n';return 1;}
}
