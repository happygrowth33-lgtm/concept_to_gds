"""Recreate public fields and per-request stage sums from two physical Gen3b collections."""
import argparse
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = ["7f7557e413799219fbd468f5bac0f381f85e27ca50d145294b46718653c90c6e",
          "e327ba12ebcf089ccb3e8e827ee1bcfab4823dcdf73ca96c88a8dc3cd82b031f"]


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def read(p):
    return json.loads(p.read_bytes())


def events(log, tag):
    return [dict(f.split("=",1) for f in line.split()[1:]) for line in log if line.startswith(tag+" ")]


def sums(rows, keys):
    return {k: sum(int(r[k]) for r in rows) for k in keys.split()}


def extract(board):
    attempts = [board/"gen3b-collection", board/"gen3b-attempt02"]
    key_fields = ("inputs","oracles","program_sha256","plan","arms","timed_rounds","source")
    manifests = [read(folder/"result/model/manifest.json") for folder in attempts]
    assert all(manifests[0][k] == manifests[1][k] for k in key_fields)
    compare = read(attempts[1]/"attempts-comparison.json")
    assert sha(attempts[1]/"attempts-comparison.json") == "d8d7619501cee37eb07211afd0a6f742c55e05ebc563e1ff0cb49fdf6a7b7a9e"
    assert all(compare["unchanged_input_fields"].values())
    measurements, repeat, binds = [], [], []
    for index, (folder, manifest) in enumerate(zip(attempts,manifests)):
        root = folder/"result"; m = root/"model"; v = read(folder/"verification.json"); term=read(folder/"terminal.json")
        assert sha(folder/"verification.json") == SOURCE[index] and v["verified"] and not v["issues"]
        assert term["workload_exit"] == term["restored_exit"] == 0 and term["restoration_confirmed"]
        inv = read(root/"COLLECTION.json")["files"]
        assert len(inv)==155 and set(inv)=={p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and p.name!="COLLECTION.json"}
        for name,rec in inv.items():
            path = root/name
            assert path.stat().st_size == rec["bytes"] and sha(path)==rec["sha256"]
        binds.append(dict(verification=SOURCE[index], collection=sha(root/"COLLECTION.json"),manifest=sha(m/"manifest.json"),
                          summary=sha(m/"summary.json"),runs=sha(m/"runs.jsonl"),terminal=sha(folder/"terminal.json"),
                          cohort=v["cohort"],golden=v["golden"],workload_exit=0,restoration_exit=0, inventory_count=len(inv)))
        runs=[json.loads(s) for s in (m/"runs.jsonl").read_text().splitlines()]
        for r,label in zip(runs,manifest["plan"],strict=True):
            err=m/(label+".stderr");out=m/(label+".json");log=err.read_text().splitlines()
            assert sha(err)==r["stderr_sha256"] and sha(out)==r["stdout_sha256"]
            assert all(r[k]==x for k,x in read(out).items())
            hooks=events(log,"KHH_HOOK"); dma=events(log,"KHH_DMA")
            workers=events(log,"GEMMA_POOL_WORKER"); pool,=events(log,"GEMMA_POOL")
            assert pool=={"mode":"pinned","members":"3","poll":"0","checked":"3"}
            assert sorted(int(w["cpus"]) for w in workers)==[0,1,2] and len({w["tid"] for w in workers})==3
            assert [(h["phase"],int(h["certified"])) for h in hooks]==[("warmup",1),("prefill",1),("decode",15)]
            assert all(h["calls"]==h["certified"] and int(h["fallback"])==int(h["errors"])==0 for h in hooks)
            if index==1:
                repeat.append(dict(label=label,**{k:r[k] for k in ("round","prompt","arm","qualify","prompt_ids","output_ids","eog",
                     "delivered_hex","status","elapsed_s","ttft_s","prefill_s","threads","stderr_sha256","stdout_sha256","counts")},
                     cpu_sample={k:r["host_before"][k] for k in ("busy_cores_0_2","busy_fraction","quiet","interval_s")}))
            if r["round"]<=0:continue
            launch=events(log,"PFL_LAUNCH");ret=events(log,"PFL_RETURN");roles=events(log,"PFL_ROLE_TIME")
            keys=lambda rec:(rec["layer"],rec["first"],rec["batch"])
            assert list(map(keys,launch))==list(map(keys,ret))
            assert len(launch)==r["counts"]["PFL"]["tiles"] and len(roles)==34 and {x["layer"] for x in roles}==set(map(str,range(17)))
            assert all(t["converter"]==r["converter"] and int(t["audit_ns"])==0 for t in launch)
            stages=sums(launch,"stage_ns quant_ns pack_ns convert_ns device_ns return_ns kernel_ns ioctl_ns submit_ns cycles")
            stages.update(sums(ret,"out_copy_ns input_prep_ns init_ns input_cpu_ns write_bytes b_responses"))
            assert stages["convert_ns"]==r["counts"]["PFL"]["convert_ns"] and stages["cycles"]==r["counts"]["PFL"]["cycles"]
            by_role={role:sums([x for x in roles if x["role"]==role],"wall_ns publish_ns") for role in ("gate","up")}
            head={x["phase"]:{k:int(x[k]) for k in ("calls","ioctl_ns","driver_ns","cycles")} for x in dma}
            measurements.append(dict(attempt=index+1,label=label,prompt=r["prompt"],round=r["round"],arm=r["arm"],
                                prefill_s=r["prefill_s"],ttft_s=r["ttft_s"],elapsed_s=r["elapsed_s"],stderr_sha256=sha(err),
                                tile_count=len(launch),pfl=stages,role=by_role,khh=head))
    facts=dict(attempts=binds, comparison_file_sha256=sha(attempts[1]/"attempts-comparison.json"),
               constant_manifest_fields=list(key_fields), qualified_pair=compare["attempts"][1]["qualified_pair"],
               observed_medians=[entry["observed_arm_medians"] for entry in compare["attempts"]],
               program_sha256=manifests[1]["program_sha256"],schedule=manifests[1]["plan"],
               runtime_input_sha256={Path(k).name:v for k,v in manifests[1]["inputs"].items()},
               oracle_sha256=manifests[1]["oracles"], source=manifests[1]["source"],
               libc6=read(attempts[1]/"verification.json")["environment"]["system_versions_after"]["libc6:arm64"])
    return {"control.json":json.dumps(facts,indent=2,sort_keys=True)+"\n",**{
        name:"".join(json.dumps(row,sort_keys=True,separators=(",",":"))+"\n" for row in rows)
        for name,rows in [("attempt02-requests.jsonl",repeat),("stage-totals.jsonl",measurements)]}}


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("board_archive",type=Path);p.add_argument("--output",type=Path)
    args=p.parse_args()
    if args.output:args.output.mkdir()
    for n,data in extract(args.board_archive).items():
        if args.output:(args.output/n).write_text(data)
        else:assert (HERE/n).read_text()==data,n
    print("PASS both 155-file collections, 40 request records, 24 primary-stage records")
