#include "hdr_renderer.hpp"
#include <iostream>
using namespace probe::hdr;
void check(bool value){if(!value)throw std::runtime_error("HDR metadata test failed");}
int main(){
    AVCodecParameters p{};
    p.codec_id=AV_CODEC_ID_HEVC;p.color_trc=AVCOL_TRC_ARIB_STD_B67;
    p.color_space=AVCOL_SPC_BT2020_NCL;p.color_primaries=AVCOL_PRI_BT2020;
    p.color_range=AVCOL_RANGE_MPEG;p.chroma_location=AVCHROMA_LOC_LEFT;
    check(hdr_preview_compatible(p));
    auto color=stream_color(p);check(color.transfer==AVCOL_TRC_ARIB_STD_B67&&color.range==AVCOL_RANGE_MPEG);
    p.color_trc=AVCOL_TRC_SMPTE2084;check(hdr_preview_compatible(p));
    p.color_space=AVCOL_SPC_BT709;check(!hdr_preview_compatible(p));
    p.color_space=AVCOL_SPC_BT2020_NCL;p.color_primaries=AVCOL_PRI_BT709;check(!hdr_preview_compatible(p));
    p.color_primaries=AVCOL_PRI_BT2020;p.color_trc=AVCOL_TRC_UNSPECIFIED;check(!hdr_preview_compatible(p));
    p.color_trc=AVCOL_TRC_SMPTE2084;p.codec_id=AV_CODEC_ID_H264;check(!hdr_preview_compatible(p));
    std::array<int32_t,9> matrix{};
    av_display_rotation_set(matrix.data(),90);check(probe::display_quarter(matrix)==3);
    av_display_rotation_set(matrix.data(),-90);check(probe::display_quarter(matrix)==1);
    std::cout<<"HDR source color contract PASS\n";
}
