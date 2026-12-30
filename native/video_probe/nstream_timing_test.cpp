#include "nstream_timing.hpp"
#include "alignment.hpp"
#include <iostream>
int main() {
    auto check=[](bool ok){if(!ok)throw std::runtime_error("test failed");};
    auto rejects=[&](auto fn){bool rejected=false;try{fn();}catch(const std::runtime_error&){rejected=true;}check(rejected);};
    for(unsigned n=1;n<=4;++n){
        probe::NStreamTimeline t(std::vector<double>(n,30));
        for(unsigned k=0;k<1800;++k){
            std::vector<double> pts;for(unsigned i=0;i<n;++i)pts.push_back(i*10.0+k/30.0);
            check(std::abs(t.accept(pts)-k/30.0)<1e-8);
        }
        check(t.covered(60));check(t.max_skew()<1e-8);
        check(t.classify_drop(0.04,0.05,0)==probe::DropStage::before_wait);
        check(t.classify_drop(0.01,0.04,0)==probe::DropStage::after_wait);
        auto g=probe::grid(n,3840,2160,false);
        check(g.width==(n==1?3840:7680)&&g.height==(n<=2?2160:4320));
        auto p=probe::grid(n,3840,2160,true);
        check(p.width==3840&&p.height==(n==2?1080:2160));
    }
    rejects([]{probe::NStreamTimeline t({});});
    rejects([]{probe::NStreamTimeline t({30,30,30,30,30});});
    rejects([]{probe::NStreamTimeline t({30,30000.0/1001});});
    rejects([]{probe::NStreamTimeline t({30,30,30});t.accept({0,0,0});t.accept({1./30,1./30,0.1});});
    rejects([]{probe::NStreamTimeline t({30,30,30});t.accept({0,0,0});t.accept({1./30-0.004,1./30,1./30+0.004});});
    const auto plan=probe::alignment_plan({0,3,-2},{2,3,4},30,3);
    check(plan.starts==std::vector<size_t>({2,5,0})&&plan.expected==58);
    check(probe::alignment_plan({0,0},{2,4},30,1).expected==30);
    check(probe::alignment_plan({0,-10},{1,2},30,2).expected==20);
    check(probe::alignment_plan({0,1},{1000000000,1000000000},30000.0/1001,600).expected==17983);
    rejects([]{probe::alignment_starts({1,0});});
    rejects([]{probe::alignment_starts({0,-300,1});});
    rejects([]{probe::alignment_starts({0,301});});
    rejects([]{probe::alignment_plan({0,60},{2,2},30,3);});
    rejects([]{probe::alignment_plan({0,0},{0,3},30,1);});
    std::cout<<"N-stream timing/layout/alignment contract passed\n";
}
