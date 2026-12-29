#include "progressive_index.hpp"
#include <iostream>
#include <stdexcept>
static void check(bool ok){if(!ok)throw std::runtime_error("progressive contract");}
int main(){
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
    std::cout<<"progressive verified prefix/transaction/PTS contract PASS\n";
}
