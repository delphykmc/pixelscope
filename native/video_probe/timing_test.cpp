#include "timing.hpp"
#include <iostream>
#include <limits>
using probe::Timeline;
void check(bool condition) {
    if (!condition) throw std::runtime_error("timing test failed");
}
template<class F> void rejects(F f) {
    try { f(); } catch (const std::runtime_error&) { return; }
    throw std::runtime_error("expected rejection");
}
int main() {
    Timeline t(30);
    check(t.accept(10) == 0);
    check(!t.covered(60));
    for (int i = 1; i < 1800; ++i) t.accept(10 + i / 30.0);
    check(t.covered(60));
    check(!t.late(0.030, 0));
    check(t.late(0.040, 0));
    check(t.classify_drop(0.030, 0.031, 0) == probe::DropStage::none);
    check(t.classify_drop(0.040, 0.041, 0) == probe::DropStage::before_wait);
    check(t.classify_drop(0.001, 0.040, 0) == probe::DropStage::after_wait);
    check(probe::relative_due_ticks(0.00000001) == -1);
    check(probe::relative_due_ticks(0.001) == -10000);
    rejects([] { probe::relative_due_ticks(0); });
    rejects([] { probe::relative_due_ticks(std::numeric_limits<double>::infinity()); });
    Timeline ntsc(30000.0 / 1001);
    for (int i = 0; i < 1799; ++i) ntsc.accept(i * 1001.0 / 30000);
    check(ntsc.covered(60));
    rejects([] { Timeline x(24); });
    rejects([] { Timeline x(30); x.accept(0); x.accept(0); });
    rejects([] { Timeline x(30); x.accept(0); x.accept(0.1); });
    rejects([] { Timeline x(30); x.accept(0); x.accept(0.030); x.accept(0.060); });
    rejects([] { Timeline x(30); x.accept(std::numeric_limits<double>::quiet_NaN()); });
    Timeline vfr(30, true);
    check(vfr.accept(10) == 0);
    check(std::abs(vfr.accept(10.09999) - 0.09999) < 1e-9);
    rejects([&] { vfr.accept(10.09); });
    rejects([] { Timeline x(30, true); x.accept(0); x.accept(0); });
    std::cout << "timing contract PASS\n";
}
