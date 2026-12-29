#pragma once
#include <atomic>
#include <stdexcept>

namespace pixelscope::video {
class OpenCancelled : public std::runtime_error {
public:
    OpenCancelled() : std::runtime_error("ENGINE_OPEN_CANCELLED") {}
};
// Called only at safe owner-thread checkpoints; never interrupts a driver,
// FFmpeg call, or destroys resources from the requesting thread.
inline void open_checkpoint(const std::atomic<bool>* cancel) {
    if (cancel && cancel->load(std::memory_order_acquire)) throw OpenCancelled{};
}
}
