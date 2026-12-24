#pragma once
#include "timing.hpp"
#include <windows.h>

namespace probe {
// One owner, one auto-reset timer. A message wake is not a deadline; the
// caller pumps messages and recomputes against its absolute steady clock.
class DeadlineWait {
    HANDLE timer_ = nullptr;
    const char* kind_ = "legacy_sleep";
public:
    explicit DeadlineWait(bool legacy) {
        if (legacy) return;
        timer_ = CreateWaitableTimerExW(nullptr, nullptr,
            CREATE_WAITABLE_TIMER_HIGH_RESOLUTION, TIMER_MODIFY_STATE | SYNCHRONIZE);
        if (timer_) {
            kind_ = "high_resolution_waitable";
        } else {
            timer_ = CreateWaitableTimerExW(nullptr, nullptr, 0, TIMER_MODIFY_STATE | SYNCHRONIZE);
            if (!timer_) throw std::runtime_error("create waitable timer failed");
            kind_ = "standard_waitable";
        }
    }
    ~DeadlineWait() { if (timer_) CloseHandle(timer_); }
    DeadlineWait(const DeadlineWait&) = delete;
    DeadlineWait& operator=(const DeadlineWait&) = delete;
    const char* kind() const { return kind_; }
    void wait(double remaining) {
        if (remaining <= 0) return;
        if (!timer_) {
            Sleep(remaining > 0.003 ? 1 : 0);
            return;
        }
        LARGE_INTEGER due{};
        due.QuadPart = relative_due_ticks(remaining);
        if (!SetWaitableTimer(timer_, &due, 0, nullptr, nullptr, FALSE))
            throw std::runtime_error("arm waitable timer failed");
        DWORD result = MsgWaitForMultipleObjectsEx(1, &timer_, INFINITE,
                                                    QS_ALLINPUT, MWMO_INPUTAVAILABLE);
        if (result != WAIT_OBJECT_0 && result != WAIT_OBJECT_0 + 1)
            throw std::runtime_error("waitable timer wait failed");
    }
};
}
