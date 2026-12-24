#include "win_wait.hpp"
#include <chrono>
#include <iostream>
#include <string>
int main() {
    probe::DeadlineWait wait(false);
    // Exercise the actual API without asserting scheduler latency.
    wait.wait(0.002); // Always arm and enter the wait API, even under descheduling.
    const auto target = std::chrono::steady_clock::now() + std::chrono::milliseconds(2);
    do {
        wait.wait(std::chrono::duration<double>(target - std::chrono::steady_clock::now()).count());
        MSG message{};
        while (PeekMessageW(&message, nullptr, 0, 0, PM_REMOVE)) {}
    } while (std::chrono::steady_clock::now() < target);
    if (std::string(wait.kind()) == "legacy_sleep") return 1;
    probe::DeadlineWait legacy(true);
    legacy.wait(0.001);
    std::cout << "waitable timer API PASS: " << wait.kind() << '\n';
}
