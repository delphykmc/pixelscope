#pragma once
#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <stdexcept>
#include <utility>
#include <vector>

namespace probe {
// Offset sign: source i frame k+offset[i] matches reference frame k.
// Rebase by the minimum offset so no source starts at a negative ordinal.
constexpr int32_t max_alignment_offset=300;
inline std::vector<size_t> alignment_starts(const std::vector<int32_t>& offsets){
    if(offsets.size()<2||offsets.size()>4||offsets.front()!=0)
        throw std::runtime_error("ALIGNMENT_REFERENCE_OR_COUNT");
    for(auto offset:offsets)
        if(offset < -max_alignment_offset||offset>max_alignment_offset)
            throw std::runtime_error("ALIGNMENT_OFFSET_LIMIT");
    const auto minimum=*std::min_element(offsets.begin(),offsets.end());
    const auto maximum=*std::max_element(offsets.begin(),offsets.end());
    if(maximum-minimum>max_alignment_offset)
        throw std::runtime_error("ALIGNMENT_SPAN_LIMIT");
    std::vector<size_t> starts;
    for(auto offset:offsets)starts.push_back(static_cast<size_t>(offset-minimum));
    return starts;
}
struct AlignmentPlan {
    std::vector<size_t> starts;
    size_t expected=0;
};
// Metadata is an estimate, not decoded EOF proof. Only aligned sessions use
// the shortened common positive prefix. Each committed row still needs frames.
inline AlignmentPlan alignment_plan(const std::vector<int32_t>& offsets,
    const std::vector<double>& stream_durations,double fps,int seconds){
    auto starts=alignment_starts(offsets);
    if(stream_durations.size()!=starts.size()||seconds<1||seconds>600||
       !std::isfinite(fps)||(std::abs(fps-30)>0.001&&std::abs(fps-30000.0/1001)>0.001))
        throw std::runtime_error("ALIGNMENT_RANGE_OR_RATE");
    const auto requested=static_cast<size_t>(std::ceil(seconds*fps-.01));
    auto expected=requested;
    for(size_t i=0;i<starts.size();++i){
        const auto duration=stream_durations[i];
        if(!std::isfinite(duration)||duration<=0)
            throw std::runtime_error("ALIGNMENT_DURATION_UNKNOWN");
        // Clamp before multiplication/conversion, including very long inputs.
        const auto cap=requested+starts[i];
        const auto frames=static_cast<size_t>(
            std::floor(std::min(duration,static_cast<double>(cap)/fps+1)*fps+.01));
        if(frames<=starts[i])throw std::runtime_error("ALIGNMENT_NO_OVERLAP");
        expected=std::min(expected,frames-starts[i]);
    }
    return {std::move(starts),expected};
}
}
