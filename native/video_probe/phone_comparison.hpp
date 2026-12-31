#pragma once
#include <algorithm>
#include <cmath>
#include <cstddef>
#include <stdexcept>
#include <vector>
#include "display_rotation.hpp"

namespace probe {
// Frame-ordinal comparison, not timestamp or content synchronization.
// Each row has one real output frame from every source; no hold/repetition.
struct PhoneLayout {unsigned columns, rows, cell_width, cell_height;};
inline PhoneLayout phone_layout(const std::vector<DisplayExtent>& extents){
    if(extents.empty()||extents.size()>4)throw std::invalid_argument("PHONE_RENDER_COUNT");
    unsigned width=0,height=0;
    for(const auto e:extents){
        if(!e.width||!e.height||e.width>3840||e.height>3840)
            throw std::invalid_argument("PHONE_RENDER_EXTENT");
        width=std::max(width,e.width);height=std::max(height,e.height);
    }
    const unsigned cols=extents.size()==1?1:2,rows=extents.size()<=2?1:2;
    // Composition preview is bounded; never allocate a 7680 x 7680 swap chain.
    const double scale=std::min({1.,3840./(width*cols),3840./(height*rows)});
    return {cols,rows,std::max(1u,static_cast<unsigned>(width*scale)),
        std::max(1u,static_cast<unsigned>(height*scale))};
}
struct PhoneComparisonPlan {
    std::size_t sets;
    std::vector<bool> eof_at_end;
};
inline PhoneComparisonPlan phone_comparison_plan(const std::vector<std::size_t>& counts,
                                                  double reference_fps,int seconds) {
    if(counts.size()<2||counts.size()>4||!std::isfinite(reference_fps)||
       reference_fps<1||reference_fps>120||seconds<0||seconds>600)
        throw std::invalid_argument("PHONE_COMPARISON_OPTIONS");
    for(auto count:counts)if(!count||count>18000)
        throw std::invalid_argument("PHONE_COMPARISON_COUNT_UNKNOWN_OR_LIMIT");
    auto sets=*std::min_element(counts.begin(),counts.end());
    // Positive Range is a nominal reference-frame budget, not a VFR time cut.
    if(seconds)sets=std::min(sets,static_cast<std::size_t>(std::ceil(seconds*reference_fps-.01)));
    PhoneComparisonPlan plan{sets,{}};
    for(auto count:counts)plan.eof_at_end.push_back(count==sets);
    return plan;
}
}
