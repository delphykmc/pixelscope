#include "nstream_timing.hpp"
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
    std::cout<<"N-stream timing/layout contract passed\n";
}
