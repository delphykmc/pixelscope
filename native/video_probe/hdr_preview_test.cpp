#include "hdr_preview.hpp"
#include <iostream>
#include <stdexcept>
using namespace probe::hdr;
void check(bool x,const char* label){if(!x)throw std::runtime_error(label);}
void near(double x,double y,double eps,const char* label){check(std::abs(x-y)<=eps,label);}
int main(){
    near(hlg_scene(.5),1.0/12,1e-8,"HLG branch");
    near(hlg_scene(1),1,1e-7,"HLG peak");
    near(display_nits({.75,.75,.75},Transfer::hlg).r,203,1,"HLG reference white");
    near(pq_nits(0),0,1e-8,"PQ black");
    near(pq_nits(.5080784215),100,.01,"PQ 100 nits");
    near(pq_nits(.7518270962),1000,.01,"PQ 1000 nits");
    near(pq_nits(1),10000,.01,"PQ peak");
    near(p010_code(940u<<6),940,1e-9,"P010 packing");
    const auto padded=sampling(1920,1080,1920,1088,true,true);
    near(padded.luma_scale[1],1080.0/1088,1e-7,"padded visible height");
    near(padded.chroma_offset[0],.5/1920,1e-8,"left chroma");
    near(padded.chroma_offset[1],.5/1088,1e-8,"top chroma");
    near(padded.chroma_max[1],1079.0/1088,1e-7,"exclude padded chroma");
    const auto centered=sampling(1920,1080,1920,1088,false,false);
    near(centered.chroma_offset[0],0,1e-9,"centered chroma");
    near(shoulder(203),.75,1e-12,"reference white mapping");
    for(auto transfer:{Transfer::hlg,Transfer::pq}){
        for(bool full:{false,true}){
            const double lo=full?0:64,hi=full?1023:940;
            const auto black=preview(lo,512,512,transfer,full);
            near(black.r,0,1e-9,"black");
            // Independent BT.2020 NCL primary vectors, not shader-derived.
            const double c_scale=full?1023:896;
            const auto red=preview(lo+(hi-lo)*.2627,512-c_scale*.2627/1.8814,
                                   512+c_scale*.5,transfer,full);
            const auto blue=preview(lo+(hi-lo)*.0593,512+c_scale*.5,
                                    512-c_scale*.0593/1.4746,transfer,full);
            check(red.r>.9&&red.g<.01&&red.b<.01,"red primary");
            check(blue.b>.9&&blue.r<.01&&blue.g<.01,"blue primary");
            double last=0;
            for(int i=0;i<=1023;++i){
                const auto x=preview(lo+(hi-lo)*i/1023,512,512,transfer,full);
                check(std::isfinite(x.r)&&x.r>=0&&x.r<=1,"finite range");
                check(x.r+1e-10>=last,"monotone");
                near(x.r,x.g,2e-6,"neutral RG");near(x.r,x.b,2e-6,"neutral RB");
                last=x.r;
            }
            for(auto u:{64,512,960})for(auto v:{64,512,960}){
                const auto x=preview(512,u,v,transfer,full);
                for(auto c:{x.r,x.g,x.b})check(std::isfinite(c)&&c>=0&&c<=1,"gamut clamp");
            }
        }
    }
    std::cout<<"HDR preview reference PASS\n";
}
