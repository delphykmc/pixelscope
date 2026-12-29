#pragma once
#include <cstddef>
#include <optional>
#include <stdexcept>

namespace pixelscope::video {
enum class EngineState { closed, ready, seeking, playing, paused, ended, faulted };
inline const char* state_name(EngineState state) noexcept {
    switch(state){
    case EngineState::closed:return "closed";
    case EngineState::ready:return "ready";
    case EngineState::seeking:return "seeking";
    case EngineState::playing:return "playing";
    case EngineState::paused:return "paused";
    case EngineState::ended:return "ended";
    case EngineState::faulted:return "faulted";
    }
    return "unknown";
}
// Host-thread-only lifecycle policy. The generation queue is responsible for
// rejecting asynchronous results from an invalidated request.
class EngineStateMachine {
    EngineState state_=EngineState::closed;
    std::optional<std::size_t> position_;
public:
    EngineState state()const noexcept{return state_;}
    std::optional<std::size_t> position()const noexcept{return position_;}
    bool active()const noexcept{return state_==EngineState::seeking||state_==EngineState::playing;}
    bool operational()const noexcept{return state_!=EngineState::closed&&state_!=EngineState::faulted;}
    void require_operational()const{if(!operational())throw std::logic_error("ENGINE_NOT_READY");}
    void opened(){if(state_!=EngineState::closed)throw std::logic_error("ENGINE_ALREADY_OPEN");state_=EngineState::ready;position_.reset();}
    void seek(){require_operational();state_=EngineState::seeking;}
    std::size_t next_play_ordinal(std::size_t total)const{
        require_operational();
        if(!total)throw std::logic_error("ENGINE_EMPTY_INDEX");
        if(state_==EngineState::seeking)throw std::logic_error("ENGINE_SEEK_PENDING");
        if(state_==EngineState::ended)return 0;
        return position_&&*position_+1<total?*position_+1:0;
    }
    void play(){
        require_operational();
        if(state_==EngineState::seeking)throw std::logic_error("ENGINE_SEEK_PENDING");
        state_=EngineState::playing;
    }
    void commit(std::size_t ordinal){
        if(!active())throw std::logic_error("ENGINE_COMMIT_INACTIVE");
        position_=ordinal;
    }
    void finish_seek(){if(state_!=EngineState::seeking)throw std::logic_error("ENGINE_NOT_SEEKING");state_=EngineState::paused;}
    void finish_play(){if(state_!=EngineState::playing)throw std::logic_error("ENGINE_NOT_PLAYING");state_=EngineState::ended;}
    void pause(){require_operational();if(active())state_=EngineState::paused;}
    void stop(){require_operational();state_=EngineState::ready;position_.reset();}
    void fault()noexcept{state_=EngineState::faulted;}
    void close()noexcept{state_=EngineState::closed;position_.reset();}
};
}
