"""Exercise the frozen service loop and timed port without clocking a decoder."""
import re
import subprocess as sp
import tempfile
from pathlib import Path
from prepare import HERE,RUN

def run():
    source=(HERE/"ffn_system.cpp").read_text()
    start=source.index("    void drive_hp()")
    end=source.index("    void hp_handshakes()",start)
    arbiter=source[start:end]
    # Ports record grants only. This tests the exact arbiter body in the linked harness.
    buf='''#include <algorithm>
#include <array>
#include <cassert>
#include <cstdint>
#include <iostream>
using U64=uint64_t;
struct Pins{};struct Mem{};
struct Port{
    bool read=true,write=true; unsigned r=0,w=0;
    bool wants_read(U64){return read;}
    bool wants_write(const Pins&,unsigned){return write;}
    void drive(Pins&,Mem&,unsigned,U64,bool,bool g,bool h){r+=g;w+=h;}
};
struct Arb{
    std::array<Port,4> ports;
    Pins dut;Mem memory; U64 hp_cycle=0,grants=0,denied=0;
    unsigned credit=0,priority=0,hp_ns;
'''+arbiter+'''
};
int main(){
 for(auto ns:{5u,8u}){
    Arb a{};a.hp_ns=ns;
    for(unsigned i=0;i<16000;++i){a.drive_hp();++a.hp_cycle;}
    assert(a.grants==uint64_t(ns)*12229);
    assert(a.denied);
    for(auto p:a.ports){assert(p.r>=a.grants/8 && p.r<=(a.grants+7)/8);assert(p.w>=a.grants/8 && p.w<=(a.grants+7)/8);}
    std::cout<<ns<<" ns, 16000 simultaneous eight-slot demands, "<<a.grants<<" grants; fair share within one beat\\n";
 }
}'''
    obj=RUN/"tier1/obj"
    inc=Path(sp.check_output(["verilator","-getenv","VERILATOR_ROOT"],text=True).strip())/"include"
    with tempfile.TemporaryDirectory() as t:
        p=Path(t)
        (p/"arb.cpp").write_text(buf)
        sp.run(["c++","-std=c++17","-O2",p/"arb.cpp","-o",p/"arb"],check=True)
        sp.run([p/"arb"],check=True)
        port_test=sp.check_output(["git","-C",HERE,"show","56f89930e21d8774bc631e42aaf0ee0d990fefc2:designs/gemma_decoder/tb/ffn4/ddr_port_test.cpp"],text=True)
        port_test=port_test.replace("std::pair{24u,12u}}","std::pair{24u,12u},std::pair{39u,20u}}").replace("t<96;","t<128;")
        port_test=re.sub(r"p\.drive\(d,memory,0,([^,]+),(false|true)\)",r"p.drive(d,memory,0,\1,\2,true,true)",port_test)
        (p/"port.cpp").write_text(port_test)
        sp.run(["c++","-std=c++17","-O2","-DDUAL_SIM=1","-I"+str(HERE),"-I"+str(obj),
                "-I"+str(inc),"-I"+str(inc/"vltstd"),p/"port.cpp",obj/"verilated.o",obj/"verilated_threads.o",
                obj/"Vobserved_decoder__ALL.a","-Wl,-U,__Z15vl_time_stamp64v,-U,__Z13sc_time_stampv","-pthread","-o",p/"port"],check=True)
        sp.run([p/"port",RUN.parent/"full16-run/fixture/arenas.tsv"],check=True)
    print("PASS responder only; no decoder clock edge executed")

if __name__=="__main__":run()
