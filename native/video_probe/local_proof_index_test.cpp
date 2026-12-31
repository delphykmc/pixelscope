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
    std::cout<<"sparse local proof identity/retirement PASS\n";
}
