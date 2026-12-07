"""Independent BODY4 receipt gate for one complete process stderr; exits nonzero on any mismatch."""
import argparse
from collections import defaultdict
import csv
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parent
MODEL="e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881"


def require(condition,why):
    if not condition:
        raise ValueError(why)


def fields(record,**expected):
    for key,value in expected.items():
        require(record.get(key)==str(value),f'{key}={record.get(key)} expected {value} in {record}')


def read_records(lines):
    records=defaultdict(list)
    for line in lines:
        words=line.strip().split()
        if not words:continue
        tag=words[0]
        if tag.startswith(("FC_PRJ4_","FC_BODY4")):
            require("ERROR" not in tag and "ABORT" not in tag,tag)
            body={}
            for word in words[1:]:
                if "=" in word:
                    k,v=word.split("=",1)
                    require(k not in body,f"duplicate field {k} in {tag}")
                    body[k]=v
            records[tag].append(body)
    return records


def validate(records,mode,spin,forwards=None,hybrid=False,v1=False):
    with (ROOT/"evidence/shards.csv").open() as f:
        slots={}
        for r in csv.DictReader(f):
            slots.setdefault(int(r["slot"]),[]).append(r)
    require(len(slots)==126,"catalog")
    resident=mode=="resident"
    stages=records["FC_PRJ4_STAGE"]
    require(len(stages)==1,"expected one stage")
    stage=stages[0];cold=106536960 if resident else 0
    fields(stage,mode=mode,gguf_sha256=MODEL,spin_us=spin,slots=126 if resident else 0,host_weight_bytes=cold)
    epoch=int(stage["epoch"])
    require((resident and epoch>0) or (not resident and epoch==0),"stage epoch")
    jobs=records["FC_BODY4"]
    ends=[("warmup",set(slots)),("prefill_final_ffn",{i for i,rs in slots.items() if rs[0]["layer"]=="17" and rs[0]["role"].startswith("ffn_")})]+[("after_first",set(slots))]*15 if hybrid else [("body_forward",set(slots))]*forwards
    require(len(jobs)==sum(len(s) for _,s in ends),"unexpected number of collectives")
    children=defaultdict(dict)
    for r in records["FC_BODY4_CHILD"]:
        seq,port=int(r["seq"]),int(r["port"])
        require(port not in children[seq] and 0<=port<4,"duplicate or invalid child port")
        children[seq][port]=r
    require(set(children)==set(range(1,len(jobs)+1)),"extra/missing child seq")
    samples=defaultdict(dict)
    for r in records["FC_PRJ4_COPY_CMD"]:
        seq=int(r["seq"]);require(seq not in samples,"duplicate kernel sample")
        samples[seq]=r
    phases=defaultdict(lambda:defaultdict(int));seq=0
    measured=cold
    for phase,allowed in ends:
        observed=set()
        for _ in range(len(allowed)):
            r=jobs[seq];seq+=1
            i=int(r["slot"]);require(i in allowed-observed,f"unexpected or duplicate slot {i} in {phase}");observed.add(i)
            parts=slots[i];rows=sum(int(p["rows"]) for p in parts);blocks=int(parts[0]["q8_blocks"])
            stride=34*blocks;act=(stride+15)//16*16;wt=rows*stride;stage_w=0 if resident else wt
            fields(r,seq=seq,slot=i,mode=mode,tensor=parts[0]["tensor"],epoch=epoch,
                mask=15,rows=rows,blocks=blocks,act_read=4*act,weight_read=wt,input_stage_bytes=stage_w+stride,
                output_bytes=rows*8,host_weight_bytes=stage_w,host_activation_bytes=stride,
                warm_weight_user_bytes=0,resident_runs=seq if resident else 0)
            if not v1:
                fields(r,host_weight_source="api_geometry",resident_state_applicable=int(resident))
            require(set(children[seq])=={0,1,2,3},f"missing child on seq {seq}")
            for p in parts:
                port=int(p["port"]);c=children[seq][port];n=int(p["rows"]);port_w=int(p["shard_bytes"])
                fields(c,start=p["first"],rows=n,input_bytes=act+port_w,act_read=act,weight_read=port_w,output_bytes=n*8)
                beats=(n+1)//2
                require(int(c["cycles"])>0 and (beats+15)//16<=int(c["b_responses"])<=beats,"invalid worker counters")
            if samples:
                require(seq in samples,"partial kernel sample stream")
                c=samples[seq]
                fields(c,source="kernel_ioctl",valid=1,command_weight_user_bytes=stage_w)
                require(int(c["after_total"])-int(c["before_total"])==stage_w,"command copy meter")
                if seq>1:require(int(c["before_total"])==int(samples[seq-1]["after_total"]),"noncontiguous copy meter")
            measured+=stage_w
            for k,v in dict(jobs=1,host_weight=stage_w,host_activation=stride,pl_activation=4*act,pl_weight=wt,pl_output=rows*8).items():
                phases[phase][k]+=v
    if samples:require(len(samples)==seq,"extra per-command meter")
    finals=records["FC_PRJ4_COPY_FINAL"]
    if not v1 or finals:
        prepared_records=records["FC_PRJ4_COPY_PREPARED"]
        require(len(prepared_records)==1,"missing/duplicate prepare snapshot")
        prep=prepared_records[0]
        fields(prep,mode=mode,source="kernel_ioctl",stage_weight_user_bytes=cold)
        require(int(prep["probe_each"])==int(bool(samples)),"per-command probe coverage")
        require(len(finals)==1,"missing or duplicate final GET_COPY_TOTAL receipt")
        f=finals[0]
        fields(f,source="kernel_ioctl",mode=mode,valid=1,commands=seq,errno=0,
             stage_weight_user_bytes=cold,command_weight_user_bytes=measured-cold,expected_command_weight_bytes=measured-cold)
        initial,prepared,final=[int(f[k]) for k in ("initial_total","prepared_total","final_total")]
        fields(prep,initial_total=initial,prepared_total=prepared)
        require(initial>=0 and prepared-initial==cold and final-prepared==measured-cold,"incorrect cumulative kernel meter")
        if samples:require(prepared==int(samples[1]["before_total"]) and final==int(samples[seq]["after_total"]),"command meter disagrees with brackets")
    return dict(mode=mode,spin_us=spin,collectives=seq,children=4*seq,cold_host_weight=cold,
        kernel_meter=len(finals)==1,per_command_kernel_samples=len(samples),phases=phases)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("log",type=Path)
    p.add_argument("--mode",required=True,choices=["per_call","resident"]);p.add_argument("--spin-us",type=int,required=True)
    g=p.add_mutually_exclusive_group(required=True);g.add_argument("--forwards",type=int);g.add_argument("--hybrid",action="store_true")
    p.add_argument("--v1-geometry-only",action="store_true",help="Accept legacy log with no GET_COPY_TOTAL; never qualifies as kernel-metered.")
    args=p.parse_args()
    require(0<=args.spin_us<=250 and (args.mode=="resident" or not args.spin_us),"invalid poll setting")
    require(args.hybrid or args.forwards>0,"positive forward count required")
    with args.log.open(errors="replace") as f:records=read_records(f)
    print(json.dumps(validate(records,args.mode,args.spin_us,args.forwards,args.hybrid,args.v1_geometry_only),indent=2))


if __name__=="__main__":
    try:main()
    except (ValueError,KeyError) as e:sys.exit(f"receipt rejected: {e}")
