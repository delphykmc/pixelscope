#pragma once
#include "timing.hpp"
#include <algorithm>
#include <vector>
#include <string>

namespace probe {
struct Grid {
    unsigned columns, rows, width, height;
};
inline Grid grid(unsigned count, unsigned width, unsigned height, bool preview) {
    if (count < 1 || count > 4 || !width || !height || width > 3840 || height > 2160)
        throw std::runtime_error("NSTREAM_INVALID_LAYOUT");
    const unsigned columns = count == 1 ? 1 : 2, rows = count <= 2 ? 1 : 2;
    return {columns, rows, preview && count > 1 ? width : width * columns,
        preview && count > 1 ? height * rows / columns : height * rows};
}
class NStreamTimeline {
    std::vector<Timeline> streams_;
    double max_skew_ = 0;
    bool ordinal_;
public:
    explicit NStreamTimeline(const std::vector<double>& rates,bool single_vfr=false,bool ordinal=false):ordinal_(ordinal) {
        if (rates.empty() || rates.size() > 4) throw std::runtime_error("NSTREAM_COUNT");
        if(single_vfr&&!ordinal&&rates.size()!=1)throw std::runtime_error("NSTREAM_VFR_SINGLE_ONLY");
        for (double rate : rates) {
            if (!std::isfinite(rate) || (single_vfr ? rate<1||rate>120 : (std::abs(rate-30)>0.001 && std::abs(rate-30000.0/1001)>0.001)))
                throw std::runtime_error("NSTREAM_RATE_UNSUPPORTED");
            if (!ordinal&&std::abs(rate-rates.front())>0.001) throw std::runtime_error("NSTREAM_RATE_MISMATCH");
            streams_.emplace_back(rate,single_vfr);
        }
    }
    double accept(const std::vector<double>& pts) {
        if (pts.size()!=streams_.size()) throw std::runtime_error("NSTREAM_PTS_COUNT");
        double lo=0, hi=0, reference=0;
        for (size_t i=0;i<pts.size();++i) {
            double t;
            try {t=streams_[i].accept(pts[i]);}
            catch(const std::runtime_error& e){throw std::runtime_error("input"+std::to_string(i)+":"+e.what());}
            if (!i) reference=lo=hi=t;
            else {lo=std::min(lo,t);hi=std::max(hi,t);}
        }
        max_skew_=std::max(max_skew_,hi-lo);
        if (!ordinal_&&hi-lo>streams_.front().period()*0.15) throw std::runtime_error("NSTREAM_PTS_SKEW");
        return ordinal_?reference:hi;
    }
    bool covered(double duration) const {
        return std::all_of(streams_.begin(),streams_.end(),[&](const Timeline& t){return t.covered(duration);});
    }
    double max_skew() const {return max_skew_;}
    DropStage classify_drop(double before,double after,double target) const {
        return streams_.front().classify_drop(before,after,target);
    }
};
}
