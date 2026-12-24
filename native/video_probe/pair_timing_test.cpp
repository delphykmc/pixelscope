#include "pair_timing.hpp"
#include <iostream>
#include <limits>
void check(bool b) { if (!b) throw std::runtime_error("pair timing test failed"); }
template<class F> void rejects(F f) {
    try { f(); } catch (const std::runtime_error&) { return; }
    throw std::runtime_error("expected rejection");
}
int main() {
    probe::PairTimeline p(30,30);
    check(p.accept(10, 22)==0);
    for (int n=1;n<1800;++n) p.accept(10+n/30.0,22+n/30.0);
    check(p.covered(60) && p.pairs()==1800 && p.max_skew()<1e-9);
    probe::PairTimeline nt(30000.0/1001,30000.0/1001);
    for (int n=0;n<1799;++n) nt.accept(n*1001.0/30000,2+n*1001.0/30000);
    check(nt.covered(60) && nt.pairs()==1799);
    rejects([]{probe::PairTimeline x(30,30000.0/1001);});
    rejects([]{probe::PairTimeline x(29.95,29.95);});
    rejects([]{probe::PairTimeline x(30,30);x.accept(0,0);x.accept(0.1,1.0/30);});
    rejects([]{probe::PairTimeline x(30,30);x.accept(0,0);x.accept(0,1.0/30);});
    rejects([]{probe::PairTimeline x(30,30);x.accept(0,0);x.accept(0.029,0.037);});
    rejects([]{probe::PairTimeline x(30,30);x.accept(0,std::numeric_limits<double>::quiet_NaN());});
    probe::PairTimeline jitter(30,30);
    jitter.accept(0,0);
    check(std::abs(jitter.accept(0.033,0.034)-0.034)<1e-9);
    check(!jitter.covered(1));
    check(jitter.classify_drop(0.04,0.05,0)==probe::DropStage::before_wait);
    check(jitter.classify_drop(0.01,0.04,0)==probe::DropStage::after_wait);
    std::cout << "pair timing contract PASS\n";
}
