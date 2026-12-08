#!/usr/bin/env python3
"""Prove the candidate row scheduler and result hold independent of FP arithmetic."""
import argparse
import os
import subprocess
from pathlib import Path
from bench import BASE,D,gitfile,measured_specialization

def run(out):
    os.setpriority(os.PRIO_PROCESS,0,20)
    out.mkdir()
    src=(D/"gemma_q8_exact/rtl/gemma_q8_exact.sv").read_text()
    measured_specialization(src)
    # Retain the complete actual last/valid/parity/state logic; remove numerical cones
    # and their unused register assignments. Score stability follows from write enable.
    head=src[:src.index('    // Each stage')]
    body=src[src.rindex('    always @(posedge clk) begin'):]
    for s in ('                ws1 <= ws32;','                xs1 <= xs32;',
              '            if (valid_pipe[0]) scale2 <= scale;',
              '            if (valid_pipe[1]) scale3 <= scale2;'):
        if body.count(s)!=1:raise ValueError(s)
        body=body.replace(s,"")
    if src.count('if (reducing[2]) row_sum <= total;')!=1:raise ValueError("Result write enable")
    props="""
    reg init=0;
    reg [7:0] ends;
    reg ref_held,ref_parity;
    wire terminal=take && in_last;
    always @(posedge clk) begin
        init<=1;
        if (!init) assume(rst);
        if (rst) begin ends<=0; ref_held<=0; ref_parity<=0; end
        else begin
            ends<={ends[6:0],terminal};
            if (ends[6]) ref_held<=1;
            else if (out_ready && ref_held) ref_held<=0;
            if(terminal) ref_parity<=0; else if(take) ref_parity<=!ref_parity;
        end
        if(init && !rst) begin
            assert(parity==ref_parity);
            assert(result_valid==ref_held);
            assert(result_reserved==((|ends[6:0])||ref_held));
            assert($onehot0({last_pipe,reducing,result_valid}));
            assert((last_pipe & ~valid_pipe)==0);
            assert(!(valid_pipe[3] && (|reducing)));
            assert(!(reducing[2] && result_valid));
            assert(!(take && in_last && result_reserved));
        end
    end
"""
    for name,text in (("good",head),("early",head.replace('|last_pipe[2:0]','|last_pipe[1:0]')),
                      ("unreserved",head.replace(" && !(in_last && result_reserved)",""))):
        f=out/(name+'.v')
        f.write_text(text+'assign out_f32=0;\n'+body.replace('endmodule',props+'\nendmodule'))
        with (out/(name+'.log')).open('w') as log:
            cmd=f"read_verilog -formal -sv {f.name}; prep -top gemma_q8_exact; async2sync; chformal -lower; sat -seq 12 -tempinduct -maxsteps 14 -set-assumes -prove-asserts -verify"
            p=subprocess.run(["yosys","-Q","-T","-p",cmd],cwd=out,stdout=log,stderr=subprocess.STDOUT)
        s=(out/(name+'.log')).read_text()
        if name=="good" and (p.returncode or "Induction step proven: SUCCESS!" not in s):raise ValueError(s[-1200:])
        if name!="good" and (not p.returncode or "proof did fail" not in s):raise ValueError("Missing conflicting-adder failure: "+s[-600:])
        print(name,"rejected" if p.returncode else "proved",flush=True)

    # Compare the disabled policy to frozen native control for every legal or
    # illegal last marker, arbitrary out_ready, resets, and traffic gaps.
    old=gitfile(BASE,'designs/gemma_q8_exact/rtl/gemma_q8_exact.sv').decode()
    def model(text,name,signals):
        h=text[:text.index("    // Each stage")]
        h=h.replace('module gemma_q8_exact','module '+name).replace('output wire [31:0] out_f32','output wire [31:0] out_f32,output [10:0] control')
        h+=f"assign out_f32=0;assign control={{{signals}, valid_pipe, (valid_pipe & parity_pipe)}};\n"
        b=text[text.rindex('    always @(posedge clk) begin'):]
        for a in ('ws1 <= ws32;','xs1 <= xs32;','if (valid_pipe[0]) scale2 <= scale;','if (valid_pipe[1]) scale3 <= scale2;'):
            b=b.replace(a,'')
        return h+b
    miter="""
module miter(input clk,rst,v,last,ready);
wire ra,rb,va,vb;wire [10:0] ca,cb;
a original(clk,rst,v,ra,last,272'd0,272'd0,va,ready,,ca);
b #(.ROW_OVERLAP(0)) serialized(clk,rst,v,rb,last,272'd0,272'd0,vb,ready,,cb);
reg init=0;
always @(posedge clk) begin
    init<=1;
    if(!init)assume(rst);
    if(init && !rst)assert({ra,va,ca}=={rb,vb,cb});
end
endmodule
"""
    (out/'legacy.v').write_text(model(old,'a','state==RED_ROW,state==RED_HALVES,state==RED_PAIRS')+
                              model(src,'b','reducing')+miter)
    with (out/'legacy.log').open('w') as log:
        cmd="read_verilog -formal -sv legacy.v; hierarchy -top miter; prep -top miter -flatten; async2sync; chformal -lower; sat -seq 12 -tempinduct -maxsteps 16 -set-assumes -prove-asserts -verify"
        subprocess.run(['yosys','-Q','-T','-p',cmd],cwd=out,stdout=log,stderr=subprocess.STDOUT,check=True)
    print('legacy native cycle-level handshake, valid, parity and reductions equivalent')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("out",type=Path)
    run(p.parse_args().out.resolve())
