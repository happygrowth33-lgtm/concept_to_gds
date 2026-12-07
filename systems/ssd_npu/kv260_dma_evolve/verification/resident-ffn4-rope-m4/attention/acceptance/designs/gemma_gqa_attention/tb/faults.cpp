// Hazard injections and clean command reuse on one hardware instance.
#include "Vgemma_gqa_attention.h"
#include <cassert>
#include <iostream>
class Driver {
public:
    Vgemma_gqa_attention d;
    void tick(){d.clk=0;d.eval();d.clk=1;d.eval();d.clk=0;d.eval();}
    void reset(){d.resetn=0;d.start=0;d.in_valid=0;d.out_ready=0;tick();d.resetn=1;d.eval();}
    void start(unsigned pos,unsigned first,unsigned count,bool local){
        d.query_position=pos;d.cache_first=first;d.cache_count=count;d.local_window=local;d.start=1;tick();d.start=0;
    }
    void beat(unsigned value){assert(d.in_ready);d.in_valid=1;d.in_data=value;tick();d.in_valid=0;}
    int traverse(unsigned pairs,bool overflow){
        unsigned words=0;bool bad=false;
        for(unsigned t=0;t<12000 && !d.done;t++){
            d.in_valid=1;d.out_ready=(t%7!=3);
            if(d.in_ready && d.taking_kv)d.in_data=pairs;
            else d.in_data=0;
            d.eval();if(d.out_valid && d.out_ready){words++;bad|=(d.out_data&0x7f800000)==0x7f800000;}
            tick();
        }
        assert(d.done && d.fault==overflow && !bad);return words;
    }
};
int main(){
    Driver a;a.reset();
    a.start(7,1,7,0);assert(a.d.done && a.d.fault);
    a.start(131071,131071,131072,1);assert(a.d.done && a.d.fault);
    a.start(0,0,1,1);a.beat(0x7fc00000);assert(a.d.done && a.d.fault);
    a.start(0,0,1,0);for(int j=0;j<1024;j++)a.beat(0);a.beat(0x7c003c00);assert(a.d.done && a.d.fault);
    a.start(1,0,2,0);for(int j=0;j<1211;j++)a.beat(0);a.reset();
    a.start(1,0,2,0);assert(a.traverse(0x7bff0000,true)==0); // two +65504 V terms overflow the half accumulator
    a.start(0,0,1,0);assert(a.traverse(0x3c000000,false)==1024);
    std::cout<<"PASS: missing and overflowing descriptors, invalid Q/V, mid-row reset, half PV overflow, clean reuse\n";
}
