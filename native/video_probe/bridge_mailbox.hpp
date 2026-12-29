#pragma once
#include "video_bridge.h"
#include <array>
#include <optional>
#include <utility>
#include <cassert>

namespace pixelscope::video {
// Call under one external lock. Fixed-size rings guarantee no completion
// allocation after a command was admitted. outstanding = queued + executing
// + unread completions. One owner executes at most one command at a time.
template<class Command> class BridgeMailbox {
    std::array<Command,PV_COMMAND_CAPACITY> commands_{};
    std::array<pv_completion,PV_OUTSTANDING_CAPACITY> done_{};
    size_t read_=0,count_=0,done_read_=0,done_count_=0,outstanding_=0;
    uint64_t next_id_=1,active_=0,last_completed_=0;
    bool closing_=false;
    uint32_t active_kind_=0;
    void finish(uint64_t id,uint32_t kind,uint32_t result,const char* error){
        assert(done_count_<done_.size());
        auto& d=done_[(done_read_+done_count_)%done_.size()];
        d={};d.struct_size=sizeof(d);d.abi_version=PV_ABI_VERSION;d.request_id=id;d.command=kind;d.outcome=result;
        if(error)for(size_t i=0;i+1<sizeof(d.error)&&error[i];++i){
            const auto c=static_cast<unsigned char>(error[i]);d.error[i]=c>=32&&c<127?static_cast<char>(c):'?';
        }
        ++done_count_;last_completed_=id;
    }
public:
    pv_result submit(Command command,uint64_t& id){
        if(closing_)return PV_SHUTTING_DOWN;
        if(outstanding_>=done_.size()||next_id_==0)return PV_BUSY;
        const size_t tail=(read_+count_+commands_.size()-1)%commands_.size();
        const bool replace=count_&&command.kind==PV_CMD_SEEK&&commands_[tail].kind==PV_CMD_SEEK;
        if(!replace&&count_>=commands_.size())return PV_BUSY;
        command.id=next_id_++;id=command.id;++outstanding_;
        if(replace){finish(commands_[tail].id,PV_CMD_SEEK,PV_DONE_SUPERSEDED,"SUPERSEDED");commands_[tail]=std::move(command);}
        else{commands_[(read_+count_)%commands_.size()]=std::move(command);++count_;}
        return PV_OK;
    }
    std::optional<Command> take(){
        if(!count_||closing_)return std::nullopt;
        assert(!active_);
        auto& item=commands_[read_];active_=item.id;active_kind_=item.kind;
        Command value=std::move(item);item=Command{};read_=(read_+1)%commands_.size();--count_;return value;
    }
    void complete(uint32_t outcome,const char* error=nullptr){
        assert(active_);finish(active_,active_kind_,outcome,error);active_=0;active_kind_=0;
    }
    void shutdown(){
        closing_=true;
        while(count_){auto& item=commands_[read_];finish(item.id,item.kind,PV_DONE_CANCELLED,"SHUTDOWN");
            item=Command{};read_=(read_+1)%commands_.size();--count_;}
    }
    bool poll(pv_completion& result){
        if(!done_count_)return false;
        result=done_[done_read_];done_read_=(done_read_+1)%done_.size();--done_count_;--outstanding_;return true;
    }
    bool closing()const{return closing_;}
    size_t pending()const{return count_;}
    size_t completions()const{return done_count_;}
    size_t outstanding()const{return outstanding_;}
    uint64_t active()const{return active_;}
    uint64_t last_completed()const{return last_completed_;}
};
}
