#include "local_proof_index.hpp"
#include <iostream>
using namespace probe;
void check(bool ok){if(!ok)throw std::runtime_error("LOCAL_TEST");}
int main(){
    LocalProofIndex local(100);
    check(local.size()==0&&!local.get(50));
    IndexedSample a{100,2.0,123,.03};
    local.put(50,a);local.put(50,a);
    check(local.size()==1&&local.get(50)->pts==100&&!local.get(49));
    bool conflict=false;
    try{local.put(50,{101,2.1,123,.03});}catch(const std::runtime_error&){conflict=true;}
    check(conflict&&local.get(50)->pts==100);
    conflict=false;
    try{local.check_global(50,{100,2.0,456,.03});}catch(const std::runtime_error&){conflict=true;}
    check(conflict&&local.size()==1);
    conflict=false;
    try{local.check_global(50,{100,2.0,123,.04});}catch(const std::runtime_error&){conflict=true;}
    check(conflict);
    local.check_global(49,{99,1.99,123,.03});
    local.check_global(50,a);local.retire(50);check(local.size()==0&&!local.get(50));
    LocalProofIndex multi(10,4);IndexedRow row{};
    for(size_t i=0;i<4;++i)row[i]={100+static_cast<int64_t>(i),2.0+i*.1,123+i,.03};
    multi.put_row(5,row);auto other=row;other[3].pts++;
    conflict=false;try{multi.put_row(5,other);}catch(const std::runtime_error&){conflict=true;}
    check(conflict&&multi.size()==1&&multi.get_row(5)->at(3).pts==103);
    conflict=false;try{multi.check_global_row(5,other);}catch(const std::runtime_error&){conflict=true;}
    check(conflict&&multi.size()==1);multi.check_global_row(5,row);multi.retire(5);check(!multi.get_row(5));
    std::cout<<"sparse local proof identity/retirement PASS\n";
}
