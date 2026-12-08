"""Schema-only tests; all time/clock/image records below are constructed in memory."""
import copy
import hashlib
import json
import sys
import tempfile
from pathlib import Path
from timing_audit import GEOMETRY, ROM, board, simulated

def rejected(fn):
    try:
        fn()
    except (KeyError, ValueError, TypeError):
        return
    raise AssertionError("malformed record accepted")

def main(archive):
    _,timing = simulated(archive)
    clock={"period_ns":8,"bd_hz":125000000,"frequency_mhz":125}
    pl0={"name":"pl0_ref","period_ns":10,"bd_hz":100000000}
    image="f"*64
    live={"nexus,bitstream-sha256":image,"nexus,geometry-sha256":GEOMETRY,"nexus,rom-sha256":ROM,
          "compatible":"nexus,kv260-gemma-decoder-ffn4-1.0","pl0_ref_hz":100000000,"routed_decoder_clock":clock}
    source={"physical_commit":"cb952992c6248db7253c5cc91efaf6c4eefbde1d",
            "rtl_commit":"692b0fa99a6774530a119c5d3be207e87f4090b2",
            "archive_sha256":"0577a0241a8a62dadc13ef2cddb6d5e16a38a6a51017a84aaf359b1c777909ec",
            "geometry_sha256":GEOMETRY,"roms":{"deck.hex":ROM}}
    physical={"scope":"verified-physical-run","physical":{"decoder_clock":clock,"pl0_clock":pl0},
              "source":source,"payload":{"bitstream_bin_sha256":image}}
    cmds=[dict(command="BEGIN",epoch=2,issued=1,retired=1,last_pc=0,cycles=4)]
    raw=[[18,0,0,1,1,0,4,0]]
    fences=[[18,3,0,1]]
    for i,t in enumerate(timing):
        g=i>=5
        count=545 if g else 542
        v=int(t["mmio_result"]) if g else None
        cmds.append(dict(command="TOKEN",epoch=2,position=i,gather=g,input=int(t["input_id"]),output=v,
                         issued=count,retired=count,cycles=101,last_pc=count,submit_wall_ns=1808))
        raw.append([10 if g else 2,int(g),v or 0,count,count,0,101,count])
        fences.append([raw[-1][0],3,0,1])
    scope={"eog":False,"prompt_ids":[int(t["input_id"]) for t in timing[:6]],
           "output_ids":[int(t["mmio_result"]) for t in timing[5:]]}
    result={**scope,"elapsed_s":0.001,"raw_command_receipts":raw,"commands":cmds,
            "quiet_after_command":fences,"host_affinity":[0,1,2],"cpu_numeric_backend":False}
    phase={"identity":live,"phase":"candidate","rounds":[{"short":{"cycles":v,"request":{"prompt_to_final_tok_s":16000}}}
                                                         for v in (2125,2126,2127)]}
    with tempfile.TemporaryDirectory() as tmp:
        p=Path(tmp)/"child.json"
        p.write_text(json.dumps(result))
        def evaluate(tr=phase,pr=physical):
            return board(p,tr,pr,timing)
        assert evaluate()["positions"][0]["outside_busy_ns"]==1000
        for field in ("cycles","submit_wall_ns","gather"):
            bad=copy.deepcopy(result)
            del bad["commands"][1][field]
            p.write_text(json.dumps(bad));rejected(evaluate)
        for value in (0,807,2**32*8):
            bad=copy.deepcopy(result);bad["commands"][1]["submit_wall_ns"]=value
            p.write_text(json.dumps(bad));rejected(evaluate)
        p.write_text(json.dumps(result))
        for k in ("pl0_ref_hz","routed_decoder_clock","nexus,bitstream-sha256"):
            bad=copy.deepcopy(phase);del bad["identity"][k]
            rejected(lambda:evaluate(bad))
        bad=copy.deepcopy(physical);bad["source"]["archive_sha256"]="0"*64
        rejected(lambda:evaluate(phase,bad))
        p=p.with_suffix(".jsonl")
        events=[dict(event="initialized",backend="physical",native_math=False,package="gde1-ffn4",
                     geometry_sha256=GEOMETRY,rom_sha256=ROM),*cmds,
                dict(event="complete",backend="physical",physical=True,request_elapsed_ns=1000000,**scope)]
        p.write_text("".join(json.dumps(r)+"\n" for r in events))
        observed={"identity":live,"trace_sha256":hashlib.sha256(p.read_bytes()).hexdigest()}
        assert evaluate(observed)["positions"][-1]["outside_busy_ns"]==1000
        rejected(lambda:evaluate(phase))
        p.write_text(p.read_text().replace('"physical": true','"physical": false'))
        observed["trace_sha256"]=hashlib.sha256(p.read_bytes()).hexdigest()
        rejected(lambda:evaluate(observed))
    print("2 synthetic input formats accepted; 12 missing, inconsistent or nonphysical cases rejected")

if __name__=="__main__":
    main(Path(sys.argv[1]))
