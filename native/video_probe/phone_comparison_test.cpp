#include "phone_comparison.hpp"
#include "progressive_index.hpp"
#include <iostream>
#include <stdexcept>
void check(bool ok){if(!ok)throw std::runtime_error("phone comparison regression");}
int main(){
    auto layout=probe::phone_layout({{3840,2160},{2160,3840},{3840,2160}});
    check(layout.columns==2&&layout.rows==2&&layout.cell_width==1920&&layout.cell_height==1920);
    const auto full=probe::phone_comparison_plan({489,300,900},30,0);
    check(full.sets==300&&!full.eof_at_end[0]&&full.eof_at_end[1]&&!full.eof_at_end[2]);
    const auto range=probe::phone_comparison_plan({489,300,900},30,2);
    check(range.sets==60&&!range.eof_at_end[0]&&!range.eof_at_end[1]);
    const auto tie=probe::phone_comparison_plan({1,1,2},30,0);
    check(tie.sets==1&&tie.eof_at_end[0]&&tie.eof_at_end[1]);
    probe::ProgressiveIndex index({30,24,60},3,0,false,0,false,true);
    probe::IndexedRow row{};
    for(size_t n=0;n<3;++n){
        row[0]={int64_t(n*3),n*.033,0,.033};
        row[1]={int64_t(n*5),n*.1,0,.1};
        row[2]={int64_t(n*2),n*.017,0,.017};
        if(n==2){
            bool failed=false;
            try{index.append(n,row,false);}catch(const std::runtime_error&){failed=true;}
            check(failed&&index.size()==2);
        }
        index.append(n,row,n==2);
    }
    check(index.size()==3&&index.find(1,5)==1&&index.relative(2,0)==.066);
    bool failed=false;try{index.append(3,row,true);}catch(const std::logic_error&){failed=true;}
    check(failed);
    std::cout<<"phone comparison contract passed\n";
}
