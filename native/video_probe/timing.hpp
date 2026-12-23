#pragma once
#include <cmath>
#include <cstdint>
#include <stdexcept>

namespace probe {
// A deliberately narrow CFR contract. PTS is authoritative; the nominal rate
// is only used for tolerance, end-of-window coverage and late-frame policy.
class Timeline {
    double period_;
    double first_ = 0, last_ = 0;
    bool started_ = false;
    std::uint64_t ordinal_ = 0;
public:
    explicit Timeline(double fps) : period_(1.0 / fps) {
        if (!std::isfinite(fps) || fps < 29.9 || fps > 30.1)
            throw std::runtime_error("expected 30 or 29.97 fps");
    }
    double period() const { return period_; }
    double accept(double pts) {
        if (!std::isfinite(pts)) throw std::runtime_error("missing PTS");
        if (!started_) {
            first_ = last_ = pts;
            started_ = true;
        } else {
            const double delta = pts - last_;
            if (std::abs(delta - period_) > period_ * 0.15)
                throw std::runtime_error("unsupported non-CFR or discontinuous PTS");
            ++ordinal_;
            if (std::abs((pts - first_) - ordinal_ * period_) > period_ * 0.15)
                throw std::runtime_error("unsupported cumulative CFR drift");
            last_ = pts;
        }
        return pts - first_;
    }
    bool late(double elapsed, double target) const {
        return elapsed - target >= period_;
    }
    bool covered(double duration) const {
        return started_ && last_ - first_ + period_ >= duration - period_ * 0.01;
    }
};
}
