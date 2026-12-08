#!/usr/bin/env python3
"""Run the frozen line-buffer regression benches and prove the new bounds cone."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

PARENT = "692b0fa99a6774530a119c5d3be207e87f4090b2"
TESTS = "6ff4c4c2722a0c18ddd1423c4e540c2abb2f7c51"
SCHEDULER = "designs/gemma_decoder/rtl/gemma_decoder.v"
TRANSPORT = "designs/gemma_tensor_move/rtl/gemma_tensor_axi.sv"
SUITE = "designs/gemma_decoder/tb/readline/"

def run(args, log, cwd):
    with log.open("w") as out:
        return subprocess.run(args, cwd=cwd, stdout=out, stderr=subprocess.STDOUT).returncode

def frozen(repo, rev, path):
    return subprocess.check_output(["git", "-C", str(repo), "show", rev+":"+path])

def sha(content):
    return hashlib.sha256(content).hexdigest()

def compare_bounds(ref, candidate, out, native):
    # Extract the actual RTL, including the session/retirement qualifier. The
    # SAT problem independently quantifies each region base and each 64-bit end.
    blocks = []
    for label, source in [("reference",ref),("candidate",candidate)]:
        start=source.index("    wire [4:0] line_in_arena;")
        end=source.index(";",source.index("    assign line_contained",start))+1
        blocks.append("""
module """+label+"""(input [31:0] line_probe_addr, input [159:0] bases,
    input [319:0] ends, input [2:0] state, input session_valid, output line_contained);
    localparam WAIT_RETIRE=4;
    wire [31:0] arena_base[2:6];
    wire [63:0] arena_end[2:6];
    genvar i;
    for (i=2;i<=6;i=i+1) begin
        assign arena_base[i] = bases[(i-2)*32 +: 32];
        assign arena_end[i] = ends[(i-2)*64 +: 64];
    end
"""+source[start:end]+"\nendmodule\n")
    sv=out/"bounds_miter.sv"
    sv.write_text("".join(blocks))
    script=f"read_verilog -sv {sv}; miter -equiv -flatten reference candidate miter; prep -top miter; sat -verify -prove trigger 0 -show-inputs"
    rc=run(["yosys","-Q","-p",script],out/"bounds.log",native)
    if rc or "SUCCESS" not in (out/"bounds.log").read_text():
        raise RuntimeError("Range equivalence did not pass")

def cycle_comparison(repo, out, native):
    # Check the same externally visible control/payload at every rising edge.
    ref=out/"reference_transport.sv"
    ref.write_text(frozen(repo,PARENT,TRANSPORT).decode().replace("module gemma_tensor_axi #","module reference_transport #"))
    reference_bench=(out/"transport_tb.sv").read_text()
    marker="    gemma_tensor_axi #(.READ_LINES(1)) dut(.*);"
    outputs={"mem_ready":1,"rsp_valid":1,"rsp_data":128,"rsp_error":1,"m_axi_arvalid":1,"m_axi_araddr":32,
             "m_axi_arlen":8,"m_axi_arsize":3,"m_axi_arburst":2,"m_axi_rready":1,"m_axi_awvalid":1,
             "m_axi_awaddr":32,"m_axi_awlen":8,"m_axi_awsize":3,"m_axi_awburst":2,"m_axi_wvalid":1,
             "m_axi_wdata":128,"m_axi_wstrb":16,"m_axi_wlast":1,"m_axi_bready":1}
    checks=[("1'b1",["mem_ready","rsp_valid","m_axi_arvalid","m_axi_rready","m_axi_awvalid","m_axi_wvalid","m_axi_bready"]),
            ("rsp_valid",["rsp_error","rsp_data"]),
            ("m_axi_arvalid",["m_axi_araddr","m_axi_arlen","m_axi_arsize","m_axi_arburst"]),
            ("m_axi_awvalid",["m_axi_awaddr","m_axi_awlen","m_axi_awsize","m_axi_awburst"]),
            ("m_axi_wvalid",["m_axi_wdata","m_axi_wstrb","m_axi_wlast"])]
    lines=[marker]+[f"wire [{width-1}:0] ref_{name};" for name,width in outputs.items()]
    lines+=["reference_transport #(.READ_LINES(1)) original("+", ".join(f".{n}(ref_{n})" for n in outputs)+", .*);",
            "integer checked_cycles=0;", "always @(posedge clk) if (!reset) begin", "checked_cycles++;"]
    for enable,names in checks:
        lhs=", ".join(names); rhs=", ".join("ref_"+n for n in names)
        lines.append(f'if ({enable} && {{{lhs}}} !== {{{rhs}}}) $fatal(1,"differential port mismatch at cycle %d",checked_cycles);')
    lines+=["end",'final $display("PASS differential checked_cycles=%0d",checked_cycles);']
    dual=out/"differential.sv"
    dual.write_text(reference_bench.replace(marker,"\n".join(lines)))
    binary=out/"differential.vvp"
    if run(["iverilog","-g2012","-s","transport_tb","-o",str(binary),str(ref),str(repo/TRANSPORT),str(dual)],out/"differential.build.log",native):
        raise RuntimeError("Differential compilation")
    log=out/"differential.log"
    if run(["vvp",str(binary)],log,native) or "PASS differential checked_cycles=" not in log.read_text():
        raise RuntimeError("Differential comparison")
    return int(log.read_text().split("checked_cycles=")[-1].strip())

def prove_transport(repo, out, native):
    # Moving the hit register across the output mux changes the meaning of the
    # internal reply_data register. Compare the response port and the memory
    # itself instead. First discharge the old mux select's reachability lemma.
    ref=frozen(repo,PARENT,TRANSPORT).decode()
    active="hit_reply && (state==AR || state==R || state==AW_W || state==B)"
    lemma=out/"reference_lemma.sv"
    lemma.write_text(ref.replace("output wire mem_ready","output wire hit_while_active, output wire mem_ready")
                     .replace("endmodule","assign hit_while_active="+active+";\nendmodule"))
    proof=(f"read_verilog -sv {lemma}; chparam -set READ_LINES 1 gemma_tensor_axi; "
           "prep -top gemma_tensor_axi; memory_map; opt; "
           "sat -seq 2 -set-at 1 reset 1 -prove-skip 1 -prove hit_while_active 0 -verify; "
           "sat -tempinduct-inductonly -seq 1 -prove hit_while_active 0 -verify")
    if run(["yosys","-Q","-p",proof],out/"lemma.log",native):
        raise RuntimeError("Reference hit-select invariant")
    constrained=out/"reference_proved_invariant.sv"
    constrained.write_text(ref.replace("endmodule","always @* assume(!("+active+"));\nendmodule"))
    black=out/"exclude_internal_register.txt"
    black.write_text("reply_data\n")
    ys=out/"transport_equivalence.ys"
    ys.write_text(f"""read_verilog -formal -sv {constrained}
chparam -set READ_LINES 1 gemma_tensor_axi
proc
chformal -lower
memory_map
opt_clean
rename gemma_tensor_axi old
design -stash gold
read_verilog -sv {repo/TRANSPORT}
chparam -set READ_LINES 1 gemma_tensor_axi
proc
chformal -lower
memory_map
opt_clean
rename gemma_tensor_axi new
design -copy-from gold old
equiv_make -blacklist {black} old new equivalence
hierarchy -top equivalence
opt_clean
equiv_simple -short
equiv_induct -set-assumes -seq 2
equiv_status -assert
""")
    log=out/"transport_equivalence.log"
    if run(["yosys","-Q","-s",str(ys)],log,native) or "Equivalence successfully proven!" not in log.read_text():
        raise RuntimeError("Transport equivalence")
    return next(l.strip() for l in log.read_text().splitlines() if "are proven and 0 are unproven" in l)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("native",type=Path,help="prepared directory with the frozen deck")
    parser.add_argument("build",type=Path,help="new absolute evidence directory")
    args=parser.parse_args()
    out=args.build
    if not out.is_absolute():
        parser.error("build must be absolute")
    out.mkdir()
    native=args.native.resolve()
    repo=Path(__file__).resolve().parents[4]
    actual={p:(repo/p).read_bytes() for p in (TRANSPORT,SCHEDULER)}
    for bench in ("transport_tb.sv","ranges_tb.sv"):
        (out/bench).write_bytes(frozen(repo,TESTS,SUITE+bench))
    compare_bounds(frozen(repo,PARENT,SCHEDULER).decode(),actual[SCHEDULER].decode(),out,native)

    def simulate(label, path, original=None, changed=None):
        top="transport_tb" if path==TRANSPORT else "ranges_tb"
        if original is None:
            rtl=repo/path
        else:
            s=actual[path].decode()
            if s.count(original)!=1:
                raise ValueError("Drifted mutation target "+label)
            rtl=out/(label+".sv")
            rtl.write_text(s.replace(original,changed))
        binary=out/(label+".vvp")
        command=["iverilog","-g2012","-I",str(native),"-s",top,"-o",str(binary),str(rtl),str(out/(top+".sv"))]
        if run(command,out/(label+".build.log"),native):
            raise RuntimeError("Compilation failed for "+label)
        log=out/(label+".log")
        rc=run(["vvp",str(binary)],log,native)
        msg=log.read_text().splitlines()[0]
        if original is None:
            if rc or not msg.startswith("PASS"):
                raise ValueError("Regression failed: "+msg)
        elif rc==0 or not msg.startswith("FATAL:"):
            raise ValueError("Expected a failed observational assertion: "+label)
        return msg.replace(str(out),"BUILD")

    regressions={p:simulate(Path(p).stem,p) for p in actual}
    mutations=[
        ("unaligned_first",SCHEDULER,"arena_base[region][7:0] == 0","1'b1"),
        ("unsafe_last",SCHEDULER,"page < end_page","page <= end_page"),
        ("cross_arena",SCHEDULER,"arena_end[region][63:8]","arena_end[region == 6 ? 2 : region+1][63:8]"),
        ("wrong_slot",TRANSPORT,"data[{hit1,mem_addr[7:4]}]","data[{!hit1,mem_addr[7:4]}]"),
        ("wrong_beat",TRANSPORT,"data[{hit1,mem_addr[7:4]}]","data[{hit1,(mem_addr[7:4] ^ 4'd1)}]"),
        ("descriptor_flush",TRANSPORT,"if (line_flush) begin","if (1'b0) begin"),
        ("failed_write_alias",TRANSPORT,"if (same0) valid[0]<=0;","if (1'b0) valid[0]<=0;"),
        ("prefetch_error",TRANSPORT,"if (m_axi_rresp!=0) fill_bad<=1;","if (m_axi_rresp!=0) begin fill_bad<=1; rsp_error<=1; end"),
        ("cancel_fill",TRANSPORT,"!cancelled && !line_flush","1'b1"),
        ("early_rlast",TRANSPORT,"if (!good_frame || late_last)","if (late_last)"),
        ("late_rlast",TRANSPORT,"if (!good_frame || late_last)","if (!good_frame && m_axi_rlast && !late_last)"),
        ("reset_invalidation",TRANSPORT,"state<=IDLE;\n            valid<=0;","state<=IDLE;"),
    ]
    killed={name:simulate(name,p,old,new) for name,p,old,new in mutations}
    cycles=cycle_comparison(repo,out,native)
    equivalence=prove_transport(repo,out,native)
    receipt={"result":"PASS","transport_equivalence":equivalence,"cycle_matched_non_reset_edges":cycles,"regressions":regressions,"negative_controls":killed,
             "bounds_equivalence":"Combinational SAT miter over actual expressions; arbitrary address, all five independent 32-bit bases and 64-bit ends, session and state.",
             "rtl_sha256":{p:sha(v) for p,v in actual.items()},"reference_revision":PARENT,"bench_revision":TESTS}
    (out/"receipt.json").write_text(json.dumps(receipt,sort_keys=True,indent=2)+"\n")
    print(json.dumps(receipt,sort_keys=True))

if __name__=="__main__":
    main()
