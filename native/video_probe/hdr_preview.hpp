#pragma once
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>

namespace probe::hdr {
// Preview only: BT.2100 transfer functions, fixed 1000-nit HLG system,
// project-specific luminance shoulder, linear BT.2020 -> BT.709, sRGB output.
// No mastering or dynamic HDR10+ metadata is applied.
enum class Transfer : std::uint32_t { hlg = 0, pq = 1 };
struct RGB { double r, g, b; };
inline double hlg_scene(double x) {
    x = std::clamp(x, 0.0, 1.0);
    constexpr double a = .17883277, b = .28466892, c = .55991073;
    return x <= .5 ? x*x/3 : (std::exp((x-c)/a)+b)/12;
}
inline double pq_nits(double x) {
    constexpr double m1 = 2610.0/16384, m2 = 2523.0/32;
    constexpr double c1 = 3424.0/4096, c2 = 2413.0/128, c3 = 2392.0/128;
    const double p = std::pow(std::clamp(x, 0.0, 1.0), 1/m2);
    return 10000*std::pow(std::max(p-c1,0.0)/(c2-c3*p),1/m1);
}
inline double luminance(RGB x) { return .2627*x.r + .6780*x.g + .0593*x.b; }
inline RGB scale(RGB x,double s) { return {x.r*s,x.g*s,x.b*s}; }
inline RGB display_nits(RGB signal, Transfer transfer) {
    if(transfer==Transfer::pq)return {pq_nits(signal.r),pq_nits(signal.g),pq_nits(signal.b)};
    RGB scene{hlg_scene(signal.r),hlg_scene(signal.g),hlg_scene(signal.b)};
    return scale(scene,1000*std::pow(std::max(luminance(scene),0.0),.2));
}
inline double shoulder(double nits) {
    // 203-nit reference white -> .75 SDR linear; continuous, monotone
    // highlight shoulder approaching 1. No display-specific adaptation.
    return nits <= 203 ? .75*std::max(nits,0.0)/203
                       : 1-.25*std::exp(-(nits-203)/300);
}
inline double srgb(double v) {
    v=std::clamp(v,0.0,1.0);
    return v<=.0031308 ? 12.92*v : 1.055*std::pow(v,1/2.4)-.055;
}
inline RGB preview(double y_code,double u_code,double v_code,Transfer transfer,bool full_range) {
    const double y=full_range? y_code/1023 : (y_code-64)/876;
    const double u=(u_code-512)/(full_range?1023:896);
    const double v=(v_code-512)/(full_range?1023:896);
    // BT.2020 non-constant luminance (nonlinear R'G'B' domain).
    const RGB signal{y+1.4746*v,y-.1645531268*u-.5713531268*v,y+1.8814*u};
    const RGB nits=display_nits(signal,transfer);
    const double l=luminance(nits);
    const RGB x=scale(nits,l>0?shoulder(l)/l:0);
    // Linear gamut transform; clipped out-of-gamut residuals are preview-only.
    return {srgb(1.660491*x.r-.587641*x.g-.072850*x.b),
            srgb(-.124550*x.r+1.132900*x.g-.008350*x.b),
            srgb(-.018151*x.r-.100579*x.g+1.118730*x.b)};
}
inline double p010_code(std::uint16_t word) { return word/64.0; }
// Constant buffer matches HLSL packing; geometry parameters allow a later
// renderer to sample the visible crop and chroma siting in a padded texture.
struct alignas(16) ShaderParams {
    std::uint32_t transfer=0,full_range=0;
    std::uint32_t rotation=0;
    float reserved=0;
    float luma_scale[2]{1,1},chroma_scale[2]{1,1};
    float chroma_offset[2]{},luma_offset[2]{};
    float luma_min[2]{},luma_max[2]{1,1};
    float chroma_min[2]{},chroma_max[2]{1,1};
};
static_assert(sizeof(ShaderParams)==80);
// Visible even 4:2:0 image, no nonzero AVFrame crop. Chroma siting shifts
// a left/top-left chroma sample to the corresponding luma sample center.
inline ShaderParams sampling(unsigned width,unsigned height,unsigned texture_width,
                             unsigned texture_height,bool left,bool top) {
    ShaderParams p;
    const unsigned visible[2]{width,height},storage[2]{texture_width,texture_height};
    for(unsigned i=0;i<2;++i){
        const float w=static_cast<float>(storage[i]),v=static_cast<float>(visible[i]);
        p.luma_scale[i]=p.chroma_scale[i]=v/w;
        p.luma_min[i]=.5f/w;p.luma_max[i]=(v-.5f)/w;
        p.chroma_min[i]=1/w;p.chroma_max[i]=(v-1)/w;
        p.chroma_offset[i]=(i==0?left:top)?.5f/w:0;
    }
    return p;
}
}
