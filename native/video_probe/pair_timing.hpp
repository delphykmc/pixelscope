#pragma once
#include "timing.hpp"
#include <algorithm>
namespace probe {
// Pair by ordinal after normalizing each real first PTS. This is not
// automatic content alignment; caller confirms that starts correspond.
class PairTimeline {
    Timeline a_, b_;
    double max_skew_ = 0;
    std::uint64_t pairs_ = 0;
public:
    PairTimeline(double fps_a, double fps_b) : a_(fps_a), b_(fps_b) {
        auto supported = [](double fps) {
            return std::abs(fps - 30.0) <= 0.001 || std::abs(fps - 30000.0/1001) <= 0.001;
        };
        if (!supported(fps_a) || !supported(fps_b))
            throw std::runtime_error("PAIR_RATE_UNSUPPORTED");
        if (std::abs(fps_a - fps_b) > 0.001)
            throw std::runtime_error("PAIR_RATE_MISMATCH");
    }
    double accept(double pts_a, double pts_b) {
        const double a = a_.accept(pts_a), b = b_.accept(pts_b);
        const double skew = std::abs(a - b);
        max_skew_ = std::max(max_skew_, skew);
        if (skew > a_.period() * 0.15)
            throw std::runtime_error("PAIR_PTS_SKEW");
        ++pairs_;
        return std::max(a, b); // neither frame early
    }
    bool covered(double duration) const { return a_.covered(duration) && b_.covered(duration); }
    double max_skew() const { return max_skew_; }
    std::uint64_t pairs() const { return pairs_; }
    DropStage classify_drop(double before, double after, double target) const {
        return a_.classify_drop(before, after, target);
    }
};
}
