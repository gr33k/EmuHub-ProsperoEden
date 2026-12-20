#pragma once
#include <cstdint>
namespace Eden::Quick {
// Options may arrive before the touchpad click. Give the chord priority over
// guest Plus. No waiting in the poller. A short solo tap is replayed on release.
struct OptionsGate {
    uint64_t start=0, end=0, previous=0;
    bool pending=false, held=false;
    bool sample(uint64_t now, bool down, bool block) {
        if (block || now<previous) { *this={}; return false; }
        previous=now;
        if (down) {
            if(!pending){pending=true;start=now;end=0;}
            if(now-start>=135000)held=true;
            return held;
        }
        if(pending) {
            if(!held)end=now+46000;
            pending=held=false;
        }
        return now<end;
    }
};
inline OptionsGate options_gate;
}
