// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <mutex>
#include <cstdint>
namespace Eden::NativeView {
struct Frame {
    char line[8][29]{};
    unsigned cursor=0, count=0, generation=0;
};
inline std::mutex lock;
inline Frame frame;
inline Frame read() {
    std::lock_guard<std::mutex> guard(lock);
    return frame;
}
inline void publish(const Frame& value) {
    std::lock_guard<std::mutex> guard(lock);
    frame=value;
}
}
