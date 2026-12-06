"""Replay both actual decode Q/K inputs into frozen P=8 score RTL under backpressure."""
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from verify import cast16, exact_scores, load, online

SOURCE=HERE/"frozen-score"
COMMIT="4ff778066023c2f6863b1386cb514951716f0f81"
TREE="systems/ssd_npu/kv260_offline_matrix/qk-datapath"

FROZEN={
    "qk_fx2fp32.sv":"c9686a7d2ea4ab07f7e16e4c65a7f0cef53a9c9cdf27030c02b3a7c811a0bc0e",
    "qk_head.sv":"9c15bd1be471567bd9387042cd2499cc47a6876a5afb1bd9b571c91e4e9f8cad",
    "qk_lane.sv":"bb0263a31dcecd5a46a1d7dc43f5a43c95045d9e615f6fb8aa7a7168c23e073c",
    "qk_score_unit.sv":"5255995d36d7f7836aa9086563d2ec4b4155996da20f9906d3cf1c1aed1ce4ce"}
P=8

def pack(coords):
    return int.from_bytes(coords.astype("<f2").tobytes(),"little")

def write_mem(out,name,words,digits):
    (out/(name+".hex")).write_text("".join(f"{int(w):0{digits}x}\n" for w in words))

def main():
    for file in [*(f"rtl/{name}" for name in FROZEN),"tb/qk_score_unit_tb.sv"]:
        dest=SOURCE/file
        dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_bytes(subprocess.check_output(["git","show",f"{COMMIT}:{TREE}/{file}"],cwd=HERE))
    rtl=[SOURCE/"rtl"/k for k in FROZEN]
    for path in rtl:
        assert hashlib.sha256(path.read_bytes()).hexdigest()==FROZEN[path.name]
    # Only the bench changes: expose the existing scale parameter and monitor
    # actual handshakes so software can consume the observed RTL score words.
    tb=(SOURCE/"tb/qk_score_unit_tb.sv").read_text()
    assert ".P(P), .H(H)) dut" in tb
    tb=tb.replace("parameter D    = 256;","parameter D    = 256;\n    parameter SHIFT = 0;")
    tb=tb.replace(".P(P), .H(H)) dut",".P(P), .H(H), .SCALE_SHIFT(SHIFT)) dut")
    tb=tb.replace("endmodule",'''    integer source_gaps=0;
    integer sink_stalls=0;
    always @(posedge clk) if (!rst) begin
        if (ph==2 && k_ready && !k_valid) source_gaps<=source_gaps+1;
        if (s_valid && !s_ready) sink_stalls<=sink_stalls+1;
        if (s_valid && s_ready) $display("SCORE %h %h",s_nonfinite,s_data);
    end
    final $display("observed_source_gaps=%0d observed_sink_stalls=%0d",source_gaps,sink_stalls);
endmodule''')
    (HERE/"instrumented_tb.sv").write_text(tb)
    report={"source_commit":COMMIT,"source_sha256":FROZEN,"tests":[]}
    for shift in (0,4):
        exe=HERE/f"p8_s{shift}.vvp"
        build=subprocess.run(["iverilog","-g2012","-s","qk_score_unit_tb",
            "-Pqk_score_unit_tb.P=8",f"-Pqk_score_unit_tb.SHIFT={shift}",
            "-o",str(exe),*map(str,rtl),str(HERE/"instrumented_tb.sv")],text=True,capture_output=True,check=True)
        (HERE/f"compile-s{shift}.log").write_text(build.stdout+build.stderr)
        for name in ("short","storage"):
            directory=HERE/f"{name}-s{shift}"
            directory.mkdir(exist_ok=True)
            records=load(HERE.parent/(name+".bin"))[1]
            q=records["Qcur-0"][1][0]
            k=records["cache_k"][1][0]
            v=records["cache_v"][1][0]
            assert np.array_equal(k,cast16(k))
            gold_scaled=exact_scores(q,k)
            gold_words=(gold_scaled if shift==4 else gold_scaled*16).view("<u4")
            write_mem(directory,"q",(pack(q[:,b:b+P]) for b in range(0,256,P)),4*P*4)
            write_mem(directory,"k",(pack(row[b:b+P]) for row in k for b in range(0,256,P)),P*4)
            write_mem(directory,"meta",[len(k),1],8)
            write_mem(directory,"plan",[1]+[0]*(len(k)-1),1)
            write_mem(directory,"exp",(int.from_bytes(gold_words[:,i].tobytes(),"little") for i in range(len(k))),33)
            trace=subprocess.check_output(["vvp","-n",str(exe),f"+vecdir={directory}","+mode=1","+seed=101"],
                                          stderr=subprocess.STDOUT,text=True)
            (directory/"sim.log").write_text(trace)
            assert "RESULT PASS" in trace
            counters=re.search(r"observed_source_gaps=(\d+) observed_sink_stalls=(\d+)",trace)
            assert counters and int(counters[1]) and int(counters[2])
            observed=[]
            for flag,raw in re.findall(r"SCORE (\w+) (\w+)",trace):
                assert int(flag,16)==0
                observed.append(np.frombuffer(int(raw,16).to_bytes(16,"little"),dtype="<u4"))
            words=np.stack(observed,axis=1)
            assert np.array_equal(words,gold_words)
            hardware_scores=words.view(np.float32)/(1 if shift==4 else 16)
            assert np.array_equal(hardware_scores,gold_scaled)
            output=online(hardware_scores,v,32)
            assert np.array_equal(output.view(np.uint32),online(gold_scaled,v,32).view(np.uint32))
            diff=np.abs(output.astype(np.float64)-records["native_output"][1][0])
            report["tests"].append({"prompt":name,"keys":len(k),"heads":4,"P":P,"scale_shift":shift,
                "seed":101,"source_gap_cycles":int(counters[1]),"sink_stall_cycles":int(counters[2]),
                "rtl_score_words_checked":words.size,"score_word_mismatches":0,
                "software_online_output_components_equal_to_v1":output.size,
                "software_online_output_max_abs_vs_native":float(diff.max()),
                "software_online_output_above_1e-5_vs_native":int((diff>1e-5).sum())})
    (HERE/"results.json").write_text(json.dumps(report,indent=2)+"\n")
    for item in report["tests"]: print(item)
if __name__=="__main__":
    main()
