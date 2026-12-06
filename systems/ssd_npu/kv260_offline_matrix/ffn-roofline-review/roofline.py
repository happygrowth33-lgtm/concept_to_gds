"""Operator roofline and fixed-prefill throughput crossover for four FFN engines."""
import argparse
import csv
import hashlib
import json
import statistics
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOCAL = HERE.parent / "offline-matrix"
FREQUENCIES = (100,125,150,175,200)
BANDWIDTHS = (6.75,10.0,12.8)
BATCHES = (1,8,32)
LAYERS = 18
WIDTH, HIDDEN = 640,2048
PORT_BYTES_PER_CLOCK = 4*16
RAW_MAC_PER_CLOCK = 4*32
TARGET_GAIN = 0.03

def read(path):
    return json.loads(path.read_text())

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def dump(filename, data):
    (HERE/filename).write_text(json.dumps(data,indent=2,allow_nan=False)+"\n")

def inputs(where):
    if (where/"physical").is_dir():
        phy=where/"physical"
    else:
        phy=where/"evidence/systems/ssd_npu/kv260_offline_matrix/physical"
    return {"projection":where/"projections/parallel-results.json",
            "product":where/"product-rate/comparison.json",
            "slow_sta":phy/"khh2-ooc-proj4-downclock-01/summary.json",
            "fast_sta":phy/"khh2-ooc-proj4-registered-01/summary.json"}

def get_timing(slow,fast):
    timing={int(round(r["MHz"])):{"kernel_setup_ns":r["kernel_setup_ns"],"kernel_hold_ns":r["kernel_hold_ns"],
                                 "top_hold_ns":r["hold_ns"]} for r in slow["rows"]}
    timing.update({int(round(r["constraint_mhz"])):{"kernel_setup_ns":r["dut_internal_setup_ns"],
                   "kernel_hold_ns":r["dut_internal_hold_ns"],"top_hold_ns":r["worst_hold_ns"]} for r in fast["sweep"]})
    return {f:{**timing[f],"status":"STA failed hold" if timing[f]["kernel_setup_ns"]>=0 else "STA failed setup and hold"}
            if f in timing else {"status":"untested point on unclosed route"} for f in FREQUENCIES}

def margins(product):
    req=product["source_requests"]
    assert len(req)==6
    def threshold(elapsed,n):
        return elapsed*1000*TARGET_GAIN/((1+TARGET_GAIN)*n)
    short=[r for r in req if r["prompt"]=="short"]
    per_short=[threshold(r["elapsed_s"],15) for r in short]
    per_pair=[threshold(sum(r["elapsed_s"] for r in req if r["round"]==i),30) for i in (1,2,3)]
    return {"short_trace_elapsed_ms":[1000*r["elapsed_s"] for r in short],
            "short_trace_prefill_through_first_ms":[1000*r["ttft_s"] for r in short],
            "short_required_net_saving_ms_per_decode_by_round":per_short,
            "short_median_margin_ms":statistics.median(per_short),"short_all_margin_ms":max(per_short),
            "paired_prompts_margin_ms_by_round":per_pair,"paired_all_margin_ms":max(per_pair)}

def service_calibration(proj):
    output={}
    for row in proj:
        if row["group"]!="ffn" or row["ports"]!=4:
            continue
        name="seeded_stalls" if row["stall"] else "ideal_source"
        macs=row["rows"]*WIDTH
        output[name]={"cycles":row["cycles"],"input_bytes":row["input_bytes"],
                      "result_bytes":row["dense_output_bytes"],"weight_bytes":row["weight_bytes"],
                      "macs":macs,"useful_mac_per_clock":macs/row["cycles"],
                      "payload_bytes_per_clock":row["input_bytes"]/row["cycles"],
                      "port_acceptance":row["input_bytes"]/(row["cycles"]*PORT_BYTES_PER_CLOCK)}
    assert set(output)=={"ideal_source","seeded_stalls"}
    return output

def rows(calibration, timing, budget, launch):
    scenarios=[]
    base=calibration["ideal_source"]
    for scope in ("gate_up","full_ffn_hypothetical"):
        matrices=2 if scope=="gate_up" else 3
        wmac=matrices*WIDTH*HIDDEN*LAYERS
        wbytes=wmac*34//32
        # Existing dense tile transports a padded activation per port and emits Q40.
        # Full fused proposal moves only FP32 layer input/output via its external boundary.
        edge=LAYERS*((base["input_bytes"]-base["weight_bytes"]+base["result_bytes"])
                     if scope=="gate_up" else 2*WIDTH*4)
        for tokens in BATCHES:
            macs=tokens*wmac
            total_bytes=wbytes+tokens*edge
            intensity=macs/total_bytes
            for state,cal in calibration.items():
                for mhz in FREQUENCIES:
                    ghz=mhz/1000
                    for ddr in BANDWIDTHS:
                        port_cap=PORT_BYTES_PER_CLOCK*ghz*cal["port_acceptance"]
                        beff=min(ddr,port_cap)
                        # P_cal is a sustained throughput hypothesis for blocked batches.
                        # Take a minimum of rates; port acceptance and calibration already
                        # include the source behavior and must never be multiplied together.
                        compute=cal["useful_mac_per_clock"]*ghz
                        bandwidth=beff*intensity
                        mac_rate=min(compute,bandwidth)
                        td=total_bytes/(beff*1e6)
                        tc=macs/(compute*1e6)
                        ideal_ms=max(td,tc)
                        raw_peak=RAW_MAC_PER_CLOCK*ghz
                        selection={"scope":scope,"tokens":tokens,"source":state,"MHz":mhz,
                          "timing":timing[mhz]["status"],"DDR_GB_s":ddr,
                          "weight_bytes":wbytes,"edge_bytes_per_token":edge,"MAC":macs,
                          "boundary_bytes":total_bytes,"MAC_per_byte":intensity,
                          "port_GB_s":port_cap,"eff_GB_s":beff,"cal_compute_GMAC_s":compute,
                          "bandwidth_GMAC_s":bandwidth,"useful_GMAC_s":mac_rate,
                          "active_bound":"compute" if tc>td else ("DDR" if ddr<=port_cap else "port"),
                          "compute_ms":tc,"transfer_ms":td,"overlapped_floor_ms":ideal_ms,
                          "raw_peak_128_GMAC_s":raw_peak,
                          "raw_peak_reuse_ms":max(td,macs/(raw_peak*1e6)),
                          "repeat_scalar_no_reuse_transfer_ms":tokens*(wbytes+edge)/(beff*1e6)}
                        if tokens==1:
                            replacement=ideal_ms+launch*LAYERS
                            selection.update(command_proxy_total_ms=launch*LAYERS,
                                optimistic_replacement_ms=replacement,
                                short_median_CPU_ms_for_3pct=replacement+budget["short_median_margin_ms"],
                                short_all_CPU_ms_for_3pct=replacement+budget["short_all_margin_ms"],
                                paired_all_CPU_ms_for_3pct=replacement+budget["paired_all_margin_ms"])
                        scenarios.append(selection)
    return scenarios

def plot(table,path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    fig,(ax,bx)=plt.subplots(1,2,figsize=(13.8,5.6),gridspec_kw={"width_ratios":[1.12,1]})
    fig.subplots_adjust(left=.078,right=.978,bottom=.19,top=.79,wspace=.30)
    palette={6.75:"#005d83",10.0:"#aa4527",12.8:"#6852a0"}
    fig.suptitle("Four-engine FFN roofline on KV260",x=.077,y=.96,ha="left",fontsize=19,weight="bold")
    fig.text(.078,.872,"Conditional on timing repair. Every frequency shown is unclosed. No FFN board rate was measured.",fontsize=10,color="#414c58")
    use=lambda **kw:[r for r in table if all(r[k]==v for k,v in kw.items())]
    ax.set_title("A   Reusing weights shifts the limiting resource",loc="left",fontsize=11.5,weight="bold",pad=11)
    select=use(scope="gate_up",tokens=1,source="ideal_source",MHz=200)
    x=np.geomspace(.36,55,400)
    for r in select:
        d=r["DDR_GB_s"]
        ax.plot(x,np.minimum(r["cal_compute_GMAC_s"],x*r["eff_GB_s"]),color=palette[d],lw=2,ls={6.75:"-",10.:"--",12.8:":"}[d],label=f"{d:g} GB/s DDR")
    sel=use(scope="gate_up",MHz=200,DDR_GB_s=10.0,source="ideal_source")
    for r in sel:
        xx=r["MAC_per_byte"]; yy=r["useful_GMAC_s"]
        ax.scatter(xx,yy,s=55,facecolors="white",edgecolors="#272b31",zorder=4)
        ax.annotate(f"b={r['tokens']}",(xx,yy),xytext=(0,11),textcoords="offset points",ha="center",fontsize=9)
    ax.set_xscale("log");ax.set_xlim(.36,55);ax.set_ylim(0,15.2)
    ax.set_xticks([.5,1,2,4,8,16,32]);ax.set_xticklabels(["0.5","1","2","4","8","16","32"])
    ax.set_xlabel("Arithmetic intensity (useful MAC per shared byte)")
    ax.set_ylabel("Conditional throughput (GMAC/s)");ax.legend(loc="lower right",fontsize=8,frameon=False)
    ax.text(.03,.055,"200 MHz scenario · ideal source",transform=ax.transAxes,fontsize=8.5,color="#50555c")
    bx.set_title("B   Timing repair has a bandwidth-dependent payoff",loc="left",fontsize=11.5,weight="bold",pad=11)
    for ddr in BANDWIDTHS:
        for state,ls in (("ideal_source","-"),("seeded_stalls","--")):
            data=use(scope="gate_up",tokens=1,DDR_GB_s=ddr,source=state)
            bx.plot([r["MHz"] for r in data],[r["overlapped_floor_ms"] for r in data],
                    color=palette[ddr],linestyle=ls,marker="o" if state=="ideal_source" else "x",
                    markerfacecolor="white",markersize=4,linewidth=1.6)
    bx.set_xlabel("Hypothetical common fabric and engine clock (MHz)")
    bx.set_ylabel("Gate + up, 18 layers (ms per decode token)")
    bx.set_xticks(FREQUENCIES);bx.set_ylim(bottom=3.2)
    bx.text(.98,.97,"Solid / open circles: ideal source\nDashed / crosses: seeded ~25% stalls",
            transform=bx.transAxes,ha="right",va="top",fontsize=8.3)
    for panel in (ax,bx):
        panel.grid(axis="both",alpha=.17);panel.spines[["top","right"]].set_visible(False)
    fig.text(.078,.038,"Gate/up uses the RTL's 64-bit result boundary. Prefill b=8/32 assumes weight reuse and a new batch-capable schedule; launch costs are separate.",fontsize=8.8,color="#414c58")
    fig.savefig(path,dpi=180,metadata={"Software":"FFN roofline replay"})
    plt.close(fig)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--evidence",type=Path,default=LOCAL if LOCAL.exists() else HERE.parent)
    args=parser.parse_args()
    source=inputs(args.evidence)
    product=read(source["product"])
    cal=service_calibration(read(source["projection"]))
    timing=get_timing(read(source["slow_sta"]),read(source["fast_sta"]))
    budget=margins(product)
    launch=product["observed_pooled_setup_and_completion_ms_excl_fabric_per_head"]
    table=rows(cal,timing,budget,launch)
    eta=cal["seeded_stalls"]["port_acceptance"]
    summary={"source_sha256":{k:digest(v) for k,v in source.items()},"RTL_calibration":cal,
      "reported_timing":timing,"short_trace_budget":budget,"launch_head_proxy_ms":launch,
      "knee_MHz_at_10GB_s":{label:10e3/(64*eff) for label,eff in
                               (("wire_100pct",1.),("wire_80pct",.8),("seeded_measured",eta))},
      "packing":{"packed_bytes_per_eight_blocks":272,"beats_per_eight_blocks":17,
        "packed_MAC_per_weight_byte":32/34,"padded_MAC_per_weight_byte":32/48,
        "padded_useful_payload_loss_fraction":1-34/48,"padded_raw_increase_fraction":48/34-1},
      "old_profile_comparison_only":product["ffn_break_even"]["previous_CPU_only_build_example"],
      "scenario_count":len(table)}
    dump("roofline-results.json",summary)
    columns=list(dict.fromkeys(k for row in table for k in row))
    with (HERE/"roofline-matrix.csv").open("w",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=columns);writer.writeheader();writer.writerows(table)
    plot(table,HERE/"roofline.png")
if __name__=="__main__":
    main()
