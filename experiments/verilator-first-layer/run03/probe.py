"""Attach native score and edge-accurate AXI monitors to the frozen host harness."""
from pathlib import Path
import re

def replace(s,old,new):
    if s.count(old)!=1:raise ValueError('Missing source anchor: '+old)
    return s.replace(old,new)

def generate(arm,stage):
    s=(stage/'ffn_system.cpp').read_text()
    s=replace(s,'#include "axi_memory.hpp"','#include "axi_memory.hpp"\n#include "probe.hpp"')
    anchor='        stats.stalled[0]+=av&&!ac;'
    s=replace(s,anchor,'''        if(ac){bus_hash.header(cycle,lane,1);for(auto x:a)bus_hash.put(x);}
        if(rc){bus_hash.header(cycle,lane,2);
            for(unsigned j=0;j<4;++j)bus_hash.put(dut.m_axi_rdata[4*lane+j]);
            bus_hash.put(field(dut.m_axi_rresp,2,lane));bus_hash.put(bit(dut.m_axi_rlast,lane));}
        if(awc){bus_hash.header(cycle,lane,3);for(auto x:aw)bus_hash.put(x);}
        if(wc){bus_hash.header(cycle,lane,4);for(auto x:w)bus_hash.put(x);}
        if(bc){bus_hash.header(cycle,lane,5);bus_hash.put(field(dut.m_axi_bresp,2,lane));}
'''+anchor)
    s=replace(s,'std::all_of(region.born.begin()+offset,region.born.begin()+offset+4,\n                    [](uint8_t written){return written!=0;})',
              'region.valid_byte(offset) && region.valid_byte(offset+1) && region.valid_byte(offset+2) && region.valid_byte(offset+3)')
    s=s.replace('region.ram[offset+i]','region.at(offset+i)')
    s=replace(s,'    Vobserved_decoder dut;','    Vobserved_decoder dut;\n    RowOracle native;')
    syms=(stage/'obj/Vobserved_decoder__Syms.h').read_text()
    lane=(stage/'obj/Vobserved_decoder_gemma_head_lane.h').read_text()
    ident=re.search(r'\b((?:__PVT__)?score_id);',lane)[1]
    paths=re.findall(r'Vobserved_decoder_gemma_head_lane (\w+);',syms)
    if len(paths)!=4:raise ValueError('lane mapping')
    taps=[]
    for i,name in enumerate(paths):
        if f'__BRA__{i}__KET__' not in name:raise ValueError('physical lane order')
        root_signal=name.split('__DOT__port__')[0].removeprefix('TOP__')+f'__DOT____Vcellout__port__BRA__{i}__KET____DOT__lane__score_bits'
        signal_source=''.join(f.read_text() for f in (stage/'obj').glob('Vobserved_decoder_gemma_head_lane__*.cpp') if '__Slow' not in f.name)
        if f'__PVT__best_bits = vlSymsp->TOP.{root_signal};' not in signal_source:
            raise ValueError('Tap must be the exact value entering native lane best-score storage')
        taps.append(f'            auto& l{i}=dut.rootp->vlSymsp->{name};\n'
                    f'            if(l{i}.score_valid)native.accept({i},l{i}.{ident},dut.rootp->{root_signal});')
    s=replace(s,'    void hp_handshakes() {','    void hp_handshakes() {\n'
              +'        if(active && active->op==14){\n'+'\n'.join(taps)+'\n        }')
    s=replace(s,'        active.reset();','''        if(p==0 && idx==32){
            stamp("body",cycle);std::cout<<std::flush;
        }
        if(p==0 && idx==33){
            require(op==14 && retired==34,"LM endpoint");
            for(unsigned n:native.count)require(n==65536,"Incomplete LM output rows");
            auto& reg=memory.region(dut.cmd_dst,4);unsigned off=dut.cmd_dst-reg.base,id=0;
            for(unsigned j=0;j<4;++j){require(reg.valid_byte(off+j),"LM missing bytes");id|=unsigned(reg.at(off+j))<<(8*j);}
            require(id==native.winner,"LM argmax/DDR");
            std::cout<<"L2HEAD,"<<id<<","<<native.words[id]<<","<<cycle<<",";
            bus_hash.finish();std::cout<<"\\n";stamp("done",cycle);
            throw DiagnosticDone{};
        }
        active.reset();''')
    return replace(s,'    app.run();','    try {app.run();} catch(const DiagnosticDone&) {}')
