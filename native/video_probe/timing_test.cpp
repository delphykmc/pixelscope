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
    Timeline ntsc(30000.0 / 1001);
    for (int i = 0; i < 1799; ++i) ntsc.accept(i * 1001.0 / 30000);
    check(ntsc.covered(60));
    rejects([] { Timeline x(24); });
    rejects([] { Timeline x(30); x.accept(0); x.accept(0); });
    rejects([] { Timeline x(30); x.accept(0); x.accept(0.1); });
    rejects([] { Timeline x(30); x.accept(0); x.accept(0.030); x.accept(0.060); });
    rejects([] { Timeline x(30); x.accept(std::numeric_limits<double>::quiet_NaN()); });
    std::cout << "timing contract PASS\n";
}
