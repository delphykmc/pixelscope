#include "progressive_index.hpp"
#include "source_file_identity.hpp"
#include <iostream>
#include <stdexcept>
static void check(bool ok){if(!ok)throw std::runtime_error("progressive contract");}
int main(){
    using probe::CursorStep;
    // SMB may provide an extended ID but zero/unavailable legacy file index.
    using probe::SourceIdentityMatch;
    probe::SourceFileIdentity a{},b{};
    a.extended=probe::SourceFileId128{12,{1}};
    b.extended=a.extended;
    check(probe::compare_source_identity(a,b)==SourceIdentityMatch::same);
    a.legacy=b.legacy=probe::SourceFileId64{12,34};
    b.extended=probe::SourceFileId128{12,{2}};
    check(probe::compare_source_identity(a,b)==SourceIdentityMatch::changed);
    b.extended.reset();
    check(probe::compare_source_identity(a,b)==SourceIdentityMatch::same);
    b.legacy.reset();
    check(probe::compare_source_identity(a,b)==SourceIdentityMatch::unavailable);
    // Owner observed target PTS==actual PTS with an ordinal gap.
    check(probe::indexed_cursor_step(360,362,false,true)==CursorStep::indexed_gap);
    check(probe::indexed_cursor_step(360,362,false,false)==CursorStep::invalid);
    check(probe::indexed_cursor_step({},362,true,true)==CursorStep::invalid);
    check(probe::indexed_cursor_step({},1,true,true)==CursorStep::indexed_gap);
    check(probe::indexed_cursor_step(360,363,false,true)==CursorStep::invalid);
    check(probe::indexed_cursor_step(360,362,false,true,0)==CursorStep::invalid);
    check(probe::indexed_cursor_step({},362,true,false)==CursorStep::invalid);
    check(probe::indexed_cursor_step(362,362,false,true)==CursorStep::invalid);
    check(probe::indexed_cursor_step(362,361,false,true)==CursorStep::invalid);
    check(probe::indexed_cursor_step(361,362,false,false)==CursorStep::contiguous);

    probe::ProgressiveIndex index({30,30},30,1);
    for(size_t n=0;n<30;++n){
        probe::IndexedRow row{};
        row[0]={static_cast<int64_t>(n*100),n/30.0,n};
        row[1]={static_cast<int64_t>(n*100+500),5+n/30.0,n+100};
        if(n==10){
            auto bad=row;bad[1].seconds+=.1;
            bool rejected=false;try{index.append(n,bad);}catch(const std::runtime_error&){rejected=true;}
            check(rejected&&index.size()==n&&!index.relative(n,0));
        }
        index.append(n,row);
        check(index.size()==n+1&&index.find(0,row[0].pts)==n&&index.at(n,1).luma==n+100);
    }
    check(index.relative(29,0)&&std::abs(*index.relative(29,0)-29/30.0)<1e-9);
    check(!index.find(1,501));
    probe::ProgressiveIndex phone({29.8881},4,0,true);
    probe::IndexedRow row{};
    const double times[4]{7,7.033,7.133,7.166};
    for(size_t i=0;i<4;++i){
        row[0]={static_cast<int64_t>(i+1),times[i],0,.033};
        phone.append(i,row);
    }
    check(phone.seal_full_clip()==4);
    check(phone.size()==4&&std::abs(*phone.relative(2,1)-.1)<1e-9);
    check(phone.at(3,0).duration_seconds==.033);
    bool rejected=false;try{probe::ProgressiveIndex invalid({30,30},4,0,true);}
    catch(const std::runtime_error&){rejected=true;}
    check(rejected);
    probe::ProgressiveIndex limited({30},2,0,true);
    row[0]={1,0,0,.033};limited.append(0,row);
    row[0]={2,601,0,.033};
    rejected=false;try{limited.append(1,row);}catch(const std::runtime_error&){rejected=true;}
    check(rejected&&limited.size()==1);
    probe::ProgressiveIndex tail_limit({30},2,600,true);
    row[0]={1,0,0,.033};tail_limit.append(0,row);
    row[0]={2,599,0,2};
    tail_limit.append(1,row);
    rejected=false;try{tail_limit.seal_full_clip();}catch(const std::runtime_error&){rejected=true;}
    check(rejected&&tail_limit.size()==2);
    probe::ProgressiveIndex fallback({30},2,600,true);
    row[0]={1,0,0,.033};fallback.append(0,row);
    row[0]={2,599,0,0};fallback.append(1,row);
    check(fallback.seal_full_clip()==2&&fallback.at(1,0).duration_seconds==1);
    probe::ProgressiveIndex one({30},1,.12,true);
    row[0]={1,7,0,0};one.append(0,row);
    check(one.seal_full_clip()==1);
    check(one.at(0,0).duration_seconds==.12);
    for(size_t lost=0;lost<=4;++lost){
        probe::ProgressiveIndex edits({30},12,double(12-lost)/30,true);
        for(size_t n=0;n<12-lost;++n){
            row[0]={static_cast<int64_t>(n),n/30.0,0,1/30.0};
            edits.append(n,row);
        }
        rejected=false;
        try{check(edits.seal_full_clip()==12-lost);}catch(const std::runtime_error&){rejected=true;}
        check(rejected==(lost>2));
    }
    // A shortfall alone is not evidence of an edit: a truncated source
    // with an unchanged duration must still fail.
    probe::ProgressiveIndex truncated({30},12,.4,true);
    for(size_t n=0;n<11;++n){
        row[0]={static_cast<int64_t>(n),n/30.0,0,1/30.0};
        truncated.append(n,row);
    }
    rejected=false;try{truncated.seal_full_clip();}catch(const std::runtime_error&){rejected=true;}
    check(rejected);
    probe::ProgressiveIndex unknown_tail({30},2,1.0/30,true);
    row[0]={1,0,0,0};unknown_tail.append(0,row);
    rejected=false;try{unknown_tail.seal_full_clip();}catch(const std::runtime_error&){rejected=true;}
    check(rejected);
    probe::ProgressiveIndex outside({30},3,.025,true);
    row[0]={1,0,0,.033};outside.append(0,row);
    rejected=false;try{outside.seal_full_clip();}catch(const std::runtime_error&){rejected=true;}
    check(rejected);
    // Edit-aware prediction is not final until the last row and decoder EOF
    // are committed together. An unverified or inconsistent tail is invisible.
    probe::ProgressiveIndex fast({30},12,11.0/30,true,11);
    for(size_t n=0;n<10;++n){
        row[0]={static_cast<int64_t>(n),n/30.0,0,1/30.0};
        fast.append(n,row);
    }
    row[0]={10,10.0/30,0,1/30.0};
    rejected=false;try{fast.append(10,row);}catch(const std::runtime_error&){rejected=true;}
    check(rejected&&fast.size()==10&&!fast.relative(10,0));
    auto wrong=row;wrong[0].duration_seconds=.1;
    rejected=false;try{fast.append(10,wrong,true);}catch(const std::runtime_error&){rejected=true;}
    check(rejected&&fast.size()==10);
    check(std::abs(fast.local_final_tail(10,row[0])-1.0/30)<1e-9);
    rejected=false;try{fast.local_final_tail(10,wrong[0]);}catch(const std::runtime_error&){rejected=true;}
    check(rejected);
    auto slight=row;slight[0].duration_seconds+=.002;
    check(std::abs(fast.local_final_tail(10,slight[0])-1.0/30)<1e-9);
    fast.append(10,row,true);
    check(fast.size()==11&&fast.find(0,10)==10);
    rejected=false;try{fast.append(11,row,true);}catch(const std::logic_error&){rejected=true;}
    check(rejected);
    probe::ProgressiveIndex fast_one({30},2,1.0/30,true,1);
    row[0]={1,0,0,1/30.0};fast_one.append(0,row,true);
    check(fast_one.size()==1);
    // Two valid 30fps streams with millisecond timestamps, one shifted by
    // two source frames. The old strict duration extent would reject row 29.
    probe::ProgressiveIndex aligned({30,30},30,1,false,0,true);
    probe::ProgressiveIndex legacy({30,30},30,1);
    bool legacy_rejected=false;
    for(size_t n=0;n<30;++n){
        probe::IndexedRow shifted{};
        const auto a=static_cast<int64_t>(std::llround((n+2)*1000.0/30));
        const auto b=static_cast<int64_t>(std::llround(n*1000.0/30));
        shifted[0]={a,a/1000.0,0};
        shifted[1]={b,b/1000.0,0};
        if(n==29){
            auto gap=shifted;gap[0].seconds+=.1;
            rejected=false;try{aligned.append(n,gap);}catch(const std::runtime_error&){rejected=true;}
            check(rejected&&aligned.size()==29);
        }
        aligned.append(n,shifted);
        try{legacy.append(n,shifted);}catch(const std::runtime_error&){
            check(n==29);legacy_rejected=true;
        }
    }
    check(aligned.size()==30&&legacy_rejected&&legacy.size()==29);
    std::cout<<"progressive verified prefix/transaction/PTS contract PASS\n";
}
