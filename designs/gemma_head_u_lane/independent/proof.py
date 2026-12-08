#!/usr/bin/env python3
"""SAT on the actual RTL expansion/key cones, plus exact arithmetic range and argmax checks."""
import argparse
import hashlib
import itertools
import json
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
LANE = HERE.parent / "rtl/gemma_head_u_lane.sv"
Q8 = HERE.parents[1] / "gemma_q8_exact/rtl/gemma_q8_exact.sv"


def require(test, message):
    if not test:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def section(source, start, end):
    require(source.count(start) == source.count(end) == 1, "Unexpected RTL anchors")
    return source[source.index(start):source.index(end)]


def make_sat(source):
    expansion = section(source, "    wire flip =", "    wire dot_ready;")
    order = section(source, "    wire [31:0] order_key =", "    always @(posedge clk) begin")
    return """module proof(input [271:0] block_data,act,input [31:0] a,b,output good);
""" + expansion + """
    wire [31:0] chosen;
    genvar j;
    for (j=0;j<32;j=j+1) begin: reference
        wire signed [7:0] x = act[16+8*j+:8];
        wire signed [3:0] high_nibble = block_data[16+4*j+:4];
        wire signed [8:0] low = high_nibble * 9'sd16;
        wire signed [8:0] high = low + 9'sd15;
        wire same_sign = block_data[15] == act[15];
        wire signed [8:0] endpoint = same_sign ?
            ((x>0) ? high : low) : ((x<0) ? high : low);
        wire signed [7:0] selected = bound_block[16+8*j+:8];
        assign chosen[j] = x==0 ? (selected==low || selected==high) : selected==endpoint;
    end
    function [31:0] rtl_key(input [31:0] u_bits);
""" + order.replace("wire [31:0] order_key =", "rtl_key =") + """
    endfunction
    wire finite = a[30:23]!=255 && b[30:23]!=255;
    wire az = a[30:0]==0, bz = b[30:0]==0;
    wire equal_numeric = a==b || (az && bz);
    wire strictly_larger = !equal_numeric && (a[31]!=b[31] ? !a[31] :
                            a[31] ? a[30:0]<b[30:0] : a[30:0]>b[30:0]);
    wire key_ok = ((rtl_key(a)==rtl_key(b))==equal_numeric) &&
                  ((rtl_key(a)>rtl_key(b))==strictly_larger);
    assign good = (&chosen) && (bound_block[15:0]==block_data[15:0]) && (!finite || key_ok);
endmodule
"""


def check_sources():
    require(digest(LANE)=="ee2716797bc28552c9f1e5120a54fafce5e28e4848f4e4a9958eb691cd18ef16","Wrong U lane")
    require(digest(Q8)=="9de7d6f5bd17ab23215a1b2e36cb40af511bd2c04823bea51f53b454e2d09f04","Wrong exact q8")
    hf=sorted(p for p in (Q8.parent/"hardfloat").iterdir() if p.suffix in (".v",".vi"))
    manifest="".join(f"{digest(p)}  {p.name}\n" for p in hf)
    sha=hashlib.sha256(manifest.encode()).hexdigest()
    require(sha=="bec4edb0713f9880e2af6a39ecd4fb120500ee739f8421b93dc4b47f940eb05e","Wrong HardFloat inputs")
    return sha


def temporal(build):
    src=LANE.read_text()
    cone=section(src,"    wire [31:0] order_key =","    always @(posedge clk)\n")
    header="""module proof(input clk,resetn,start,input beat_valid,beat_ready,beat_error,
input block_valid,block_ready,loading,last_group,input [271:0] block_data,input [16:0] rows,
input [17:0] base_id,input [31:0] u_bits,input u_valid,u_ready, output good);
reg [16:0] rows_seen;
reg [17:0] best_id;
reg [31:0] best_bits,best_key;
reg [5:0] group_index;
reg numeric_fault,transport_fault;
wire [17:0] u_id=base_id+{1'b0,rows_seen};
wire take=block_valid && block_ready,score_take=u_valid && u_ready;
"""
    reference="""
reg expected_numeric,expected_transport;
reg [17:0] expected_id;
always @(posedge clk) begin
    expected_numeric <= resetn && !start &&
        (numeric_fault || (block_valid && block_ready && (&block_data[14:10])) ||
         (u_valid && u_ready && ((&u_bits[30:23]) || rows_seen>=rows)));
    expected_transport <= resetn && !start && (transport_fault || (beat_valid && beat_ready && beat_error));
    expected_id <= !resetn || start ? 0 :
        (u_valid && u_ready && (rows_seen==0 || best_key<order_key)) ? u_id : best_id;
end
assign good = {numeric_fault,transport_fault,best_id}=={expected_numeric,expected_transport,expected_id};
endmodule
"""
    variants={
        "state_original":None,
        "ignore_bad_activation":("if (block_data[14:10]", "if (!loading && block_data[14:10]"),
        "clear_earlier_bus_fault":("if (beat_valid && beat_ready && beat_error) transport_fault<=1;",
                                  "if (beat_valid && beat_ready) transport_fault<=beat_error;"),
        "replace_on_equal":("order_key>best_key","order_key>=best_key"),
        "count_unaccepted_error":("beat_valid && beat_ready && beat_error","beat_valid && beat_error")}
    for name,mutation in variants.items():
        text=cone
        if mutation:
            a,b=mutation
            require(text.count(a)==1,"Missing sequential mutation anchor")
            text=text.replace(a,b)
        f=build/(name+".sv");f.write_text(header+text+reference)
        cmd=f"read_verilog -sv {f.name}; prep -top proof; sat -seq 2 -prove-skip 1 -prove good 1 -show-ports"
        run=subprocess.run(["yosys","-Q","-T","-p",cmd],cwd=build,capture_output=True,text=True,check=True)
        (build/(name+".log")).write_text(run.stdout+run.stderr)
        require(("model found: FAIL!" if mutation else "no model found: SUCCESS!") in run.stdout,name)
    return list(variants)


def formal(build):
    src = LANE.read_text()
    variants = {
        "original": None,
        "ignore_activation_scale_sign": ("block_data[15]^act[15]", "block_data[15]"),
        "swap_even_odd_nibbles": ("16+i*4 +: 4", "16+(i^1)*4 +: 4"),
        "zero_extend_high_nibble": ("block_data[16+i*4 +: 4]", "{1'b0,block_data[16+i*4 +: 3]}"),
        "lose_negative_zero_tie": ("u_bits[30:0]==0 ?", "u_bits==0 ?"),
    }
    for label, mutation in variants.items():
        text = src
        if mutation:
            before, after = mutation
            require(text.count(before)==1, "Missing mutation anchor")
            text = text.replace(before, after)
        path = build / (label+".sv")
        path.write_text(make_sat(text))
        cmd = f"read_verilog -sv {path.name}; prep -top proof; sat -prove good 1 -show-ports"
        proc = subprocess.run(["yosys","-Q","-T","-p",cmd], cwd=build, capture_output=True, text=True, check=True)
        (build/(label+".log")).write_text(proc.stdout+proc.stderr)
        marker = "model found: FAIL!" if mutation else "no model found: SUCCESS!"
        require(marker in proc.stdout, label+" SAT result")
    return list(variants)


def rne_integer(value):
    # All inputs here are nonnegative integers. Round to 24 significant bits, ties to even.
    shift = max(0, value.bit_length()-24)
    if not shift:
        return value
    q, remainder = divmod(value,1<<shift)
    half = 1<<(shift-1)
    return (q + (remainder>half or (remainder==half and q%2==1))) << shift


def arithmetic():
    prod_min, prod_max, count = 0,0,0
    for x,w in itertools.product(range(-128,128),repeat=2):
        prod = x*w
        prod_min,prod_max = min(prod,prod_min),max(prod,prod_max)
        low = 16*(w//16)
        high = low+15
        for sw,sx in itertools.product((0,1),repeat=2):
            sign = -1 if sw!=sx else 1
            endpoint = max((low,high),key=lambda v: sign*x*v)
            require(sign*x*endpoint >= sign*prod, "Lost integer dominance")
            require(-128 <= endpoint <= 127, "Selected byte narrowed")
            count += 1
    require((prod_min,prod_max)==(-16256,16384), "Single signed product bounds")
    intervals = {}
    for n,width in ((1,16),(4,18),(8,19)):
        a,b = n*prod_min,n*prod_max
        require(-(1<<(width-1)) <= a <= b < (1<<(width-1)), "Signed RTL narrowing")
        intervals[str(n)] = [a,b,width]
    # Express all finite binary16 values as signed integers times 2^-24. This includes subnormals.
    largest=0;fin=0;zero=0;smallest=None
    for h in range(65536):
        exp,frac = (h>>10)&31, h&1023
        if exp==31: continue
        mag = frac if exp==0 else (1024+frac)<<(exp-1)
        require(mag==0 or (mag//(mag&-mag)).bit_length()<=11, "Binary16 significance")
        if mag: smallest=mag if smallest is None else min(smallest,mag)
        else: zero+=1
        largest=max(largest,mag);fin+=1
    require((fin,zero,smallest,largest)==(63488,2,1,65504<<24),"Finite scale domain")
    # Product has <=22 significant bits; the complete 2^-48 ... 65504² range is binary32 normal or zero.
    scale=65504**2
    term=rne_integer(intervals["8"][1]*scale)
    acc=0;caps=[]
    for _ in range(10):
        acc=rne_integer(acc+term);caps.append(acc)
    stages=[acc]
    for _ in range(3):
        acc=rne_integer(2*acc);stages.append(acc)
    require(acc<2**56 and acc < ((2**24-1)<<104),"Row bound exceeds finite binary32")
    require(term==562400331825152 and acc==44992020103561216,"Unexpected RNE range")
    return {"byte_and_scale_sign_cases":count,"signed_ranges_product_count":[intervals[k] for k in ("1","4","8")],
            "finite_binary16_encodings":fin,"maximum_abs_term":term,"alternating_lane_abs_caps":caps,
            "abs_caps_acc_then_three_reductions":stages,"reachable_positive_row_bits":"0x5b1fd801"}


def threshold():
    # Exhaust all three-row weak order/equality combinations over a finite test alphabet.
    # The proof for any number of IDs is in the accompanying mathematical argument.
    cases=0
    for pairs in itertools.product([(f,u) for f in (-1,0,1) for u in (-1,0,1) if f<=u],repeat=3):
        ids=range(3);seed=max(ids,key=lambda i:(pairs[i][1],-i));t=pairs[seed][0]
        full=max(ids,key=lambda i:(pairs[i][0],-i))
        winner=max((i for i in ids if pairs[i][1]>=t),key=lambda i:(pairs[i][0],-i))
        require(winner==full,"Inclusive argmax failed")
        cases+=1
    # A strict comparison loses the lower-ID winner even if the threshold row is retained.
    f=[0,0,-1];u=[0,1,0];seed=1;t=f[seed]
    require(max([seed]+[i for i in range(3) if u[i]>t],key=lambda i:(f[i],-i))==1,"Strict mutant survived")
    # A largest-U seed need not have the largest F. Using U(seed) as threshold loses ID 0.
    f=[1,-1];u=[1,2]
    require([i for i in range(2) if u[i]>=max(u)]==[1],"U-as-threshold mutant survived")
    return {"three_row_interval_tie_cases":cases,"rejected":["strict_survivor_with_seed_retention","threshold_from_U"]}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("build",type=Path);args=p.parse_args()
    args.build.mkdir();result={"pinned_lane_sha256":digest(LANE),"pinned_q8_sha256":digest(Q8),
                              "hardfloat_13_source_manifest_sha256":check_sources(),
                              "arithmetic":arithmetic(),"argmax":threshold(),"sat":formal(args.build),
                              "one_step_sat":temporal(args.build)}
    (args.build/"proof.json").write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result,indent=2))
