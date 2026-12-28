#include "engine_state.hpp"
#include <iostream>
using namespace pixelscope::video;
static void check(bool b){if(!b)throw std::runtime_error("engine state contract");}
template<class F>static void reject(F f){bool rejected=false;try{f();}catch(const std::logic_error&){rejected=true;}check(rejected);}
int main(){
    EngineStateMachine m;check(m.state()==EngineState::closed&&!m.position());
    reject([&]{m.play();});reject([&]{m.seek();});reject([&]{m.commit(0);});
    m.opened();reject([&]{m.opened();});m.seek();reject([&]{m.play();});
    m.commit(4);m.finish_seek();check(m.state()==EngineState::paused&&m.position()==4);
    m.play();m.commit(5);m.pause();check(m.position()==5&&m.state()==EngineState::paused);
    m.play();m.seek();m.pause();check(m.position()==5);
    m.play();m.commit(9);m.finish_play();check(m.state()==EngineState::ended&&m.position()==9);
    check(m.next_play_ordinal(20)==0); // even if the last frame was dropped
    m.stop();check(m.state()==EngineState::ready&&!m.position());
    m.fault();reject([&]{m.seek();});reject([&]{m.stop();});
    m.close();m.close();m.opened();m.seek();m.stop();reject([&]{m.commit(3);});
    m.close();check(!m.position());std::cout<<"engine state contract PASS\n";
}
