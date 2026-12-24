#pragma once
#include <cmath>
#include <cstdint>
#include <stdexcept>

namespace probe {
// Win32 relative waitable-timer due time in 100 ns units (negative).
// Round away from zero to avoid intentionally waking before the deadline.
inline std::int64_t relative_due_ticks(double remaining_s) {
    if (!std::isfinite(remaining_s) || remaining_s <= 0 || remaining_s > 600)
        throw std::runtime_error("invalid timer interval");
    return -static_cast<std::int64_t>(std::ceil(remaining_s * 10000000.0));
}
enum class DropStage { none, before_wait, after_wait };
// A deliberately narrow CFR contract. PTS is authoritative; the nominal rate
// is only used for tolerance, end-of-window coverage and late-frame policy.
class Timeline {
    double period_;
    double first_ = 0, last_ = 0;
    bool started_ = false;
    bool allow_vfr_;
    std::uint64_t ordinal_ = 0;
public:
    explicit Timeline(double fps, bool allow_vfr = false) : period_(1.0 / fps), allow_vfr_(allow_vfr) {
        if (!std::isfinite(fps) || (allow_vfr ? fps < 1 || fps > 120 : fps < 29.9 || fps > 30.1))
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
            if (delta <= 0) throw std::runtime_error("non-monotonic PTS");
            if (!allow_vfr_ && std::abs(delta - period_) > period_ * 0.15)
                throw std::runtime_error("unsupported non-CFR or discontinuous PTS");
            ++ordinal_;
            if (!allow_vfr_ && std::abs((pts - first_) - ordinal_ * period_) > period_ * 0.15)
                throw std::runtime_error("unsupported cumulative CFR drift");
            last_ = pts;
        }
        return pts - first_;
    }
    bool late(double elapsed, double target) const {
        return elapsed - target >= period_;
    }
    DropStage classify_drop(double before_wait, double after_wait, double target) const {
        if (!late(after_wait, target)) return DropStage::none;
        return late(before_wait, target) ? DropStage::before_wait : DropStage::after_wait;
    }
    bool covered(double duration) const {
        return started_ && last_ - first_ + period_ >= duration - period_ * 0.01;
    }
};
}
