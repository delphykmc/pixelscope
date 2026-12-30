#include "display_rotation.hpp"
#include <iostream>
#include <stdexcept>
using namespace probe;
void check(bool ok){if(!ok)throw std::runtime_error("rotation contract");}
int main(){
    constexpr int32_t one=65536,w=1<<30;
    check(display_quarter({one,0,0,0,one,0,0,0,w})==0);
    check(display_quarter({0,-one,0,one,0,0,0,one*1920,w})==1);
    check(display_quarter({-one,0,0,0,-one,0,one*1920,one*1080,w})==2);
    check(display_quarter({0,one,0,-one,0,0,one*1080,0,w})==3);
    check(!display_quarter({-one,0,0,0,one,0,0,0,w})); // reflection
    check(!display_quarter({one,one/2,0,0,one,0,0,0,w})); // shear
    check(!display_quarter({one,0,1,0,one,0,0,0,w})); // perspective
    check(!display_quarter({one/2,0,0,0,one/2,0,0,0,w})); // scale
    const auto e=display_extent(3840,2160,1);check(e.width==2160&&e.height==3840);
    check(display_sample(0,0,1)==std::array<double,2>{1,0});
    check(display_sample(0,0,3)==std::array<double,2>{0,1});
    check(display_sample(1,0,2)==std::array<double,2>{0,1});
    std::cout<<"Display rotation contract PASS\n";
}
