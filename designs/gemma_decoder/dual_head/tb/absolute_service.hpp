// Shared eight-way arbiter. Units are picoseconds and milli-bytes.
// One decimal GB/s credits one milli-byte per ps.
#pragma once
#include <algorithm>
#include <cstdint>
#include <stdexcept>

class AbsoluteService {
    static constexpr uint64_t beat = 16000;
    uint64_t credit = 0, capacity = 0, last = 0;
    unsigned next = 0;
public:
    unsigned rate = 0;
    uint64_t first_ps = 192000, response_ps = 96000;
    bool enabled = false;
    void configure(unsigned gbps,unsigned period_ps) {
        enabled=true;rate=gbps;
        // One HP edge's capacity plus a fractional beat; no long idle banking.
        capacity=std::max<uint64_t>(beat, uint64_t(rate)*period_ps)+beat-1;
    }
    void reset(uint64_t now) {last=now;credit=0;next=0;}
    bool read_due(uint64_t ar,uint64_t now) const {return now-ar>=first_ps;}
    bool b_due(uint64_t aw,uint64_t w,uint64_t now) const {
        return now-std::max(aw,w)>=response_ps;
    }
    unsigned grants(uint64_t now,unsigned eligible) {
        if (now<last) throw std::runtime_error("nonmonotone service clock");
        credit=std::min(capacity,credit+uint64_t(rate)*(now-last));last=now;
        unsigned grant=0;
        const unsigned first=next;
        for(unsigned n=0;n<8;n++){
            unsigned ch=(first+n)%8;
            if(!(eligible&(1u<<ch)) || (rate && credit<beat))continue;
            if(rate)credit-=beat;
            grant|=1u<<ch; next=(ch+1)%8;
        }
        return grant;
    }
};
