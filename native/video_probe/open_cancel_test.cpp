#include "open_cancel.hpp"
#include <iostream>
int main() {
    using namespace pixelscope::video;
    std::atomic<bool> cancel{false};
    open_checkpoint(nullptr);
    open_checkpoint(&cancel);
    cancel.store(true, std::memory_order_release);
    try { open_checkpoint(&cancel); }
    catch (const OpenCancelled&) {
        std::cout << "open cancellation checkpoint contract PASS\n";
        return 0;
    }
    return 1;
}
