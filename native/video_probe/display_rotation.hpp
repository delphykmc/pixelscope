#pragma once
#include <array>
#include <cstdint>
#include <optional>

namespace probe {
// FFmpeg/ISO display matrix layout: a,b,u,c,d,v,x,y,w. Accept only unit
// orthogonal rotations (translation is normalized to the visible bounding
// box); no reflection, scaling, shear, or perspective.
inline std::optional<unsigned> display_quarter(const std::array<int32_t,9>& m){
    constexpr int32_t one=65536;
    auto close_code=[](int32_t a,int32_t b){const int64_t delta=int64_t(a)-b;return delta>=-2&&delta<=2;};
    if(m[2]!=0||m[5]!=0||m[8]!=(1<<30))return {};
    constexpr int32_t rotations[4][4]{{one,0,0,one},{0,-one,one,0},{-one,0,0,-one},{0,one,-one,0}};
    for(unsigned i=0;i<4;++i){
        const auto& r=rotations[i];
        if(close_code(m[0],r[0])&&close_code(m[1],r[1])&&close_code(m[3],r[2])&&close_code(m[4],r[3]))return i;
    }
    return {};
}
struct DisplayExtent {unsigned width,height;};
inline DisplayExtent display_extent(unsigned width,unsigned height,unsigned ccw_quarters){
    return ccw_quarters%2?DisplayExtent{height,width}:DisplayExtent{width,height};
}
// Output-to-source normalized coordinates, inverse of display rotation.
inline std::array<double,2> display_sample(double u,double v,unsigned ccw_quarters){
    switch(ccw_quarters%4){case 1:return {1-v,u};case 2:return {1-u,1-v};case 3:return {v,1-u};default:return {u,v};}
}
}
