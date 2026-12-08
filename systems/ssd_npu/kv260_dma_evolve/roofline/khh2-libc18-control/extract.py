"""Project collection fields for public replay without publishing host identity or private files."""
import argparse
import datetime
import hashlib
import json
import tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ORIGINAL = "a88456faebb600619b8aee9ffd22bc5dd4093d7c50c9c36758bbb8d5709e0790"


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def lines(p):
    return [json.loads(row) for row in p.read_text().splitlines()]


def load(p):
    return json.loads(p.read_bytes())


def bracket(samples, req, first):
    start = datetime.datetime.fromisoformat(req["begin"]).timestamp()
    stop = start + req["wall_s"]
    visible = [i for i, s in enumerate(samples) if s["work"] is not None]
    left = [i for i in visible if samples[i]["real"] <= start]
    right = [i for i in visible if samples[i]["real"] >= stop]
    bootstrap = first and not left
    if bootstrap:
        left = [i for i, s in enumerate(samples) if s["pid"] is None and s["real"] <= start]
    if not left or not right:
        return {"bounded": False}
    window = samples[left[-1]:right[0]+1]
    a, b = window[0], window[-1]
    return dict(bounded=True, bootstrap=bootstrap, sample_count=len(window), clock_ticks_hz=a["hz"],
                stable_trial=bootstrap or a["pid"] == b["pid"], start_pad_s=start-a["real"],
                end_pad_s=b["real"]-stop, bracket_s=b["mono"]-a["mono"],
                clock_disagreement_s=abs((b["real"]-a["real"])-(b["mono"]-a["mono"])),
                max_gap_s=max(y["mono"]-x["mono"] for x,y in zip(window, window[1:])),
                busy_ticks=b["busy"]-a["busy"], client_ticks=b["work"]-(0 if bootstrap else a["work"]),
                endpoint_acquisition_time_s=a["duration"]+b["duration"],
                fixed_clocks=all(x["freq"] == [["userspace", "1333333"]]*3 for x in window),
                sensor_coverage=all(x["temp_C"] for x in window), apt_lock_seen=any(x["apt_lock"] for x in window),
                peak_sensor_C=max(max(x["temp_C"].values()) for x in window))


def extract(s):
    r = s/"collected/result"
    o = s/"collected/observer"
    report = load(s/"replay.json")
    assert sha(s/"replay.json") == ORIGINAL and sha(s/"evidence.tgz") == report["archive_sha256"]
    with tarfile.open(s/"evidence.tgz") as tar:
        checked = set()
        for item in tar:
            if item.isdir():
                continue
            assert item.isfile() and item.name.startswith(("observer/", "result/")) and ".." not in Path(item.name).parts
            assert tar.extractfile(item).read() == (s/"collected"/item.name).read_bytes()
            checked.add(item.name)
    assert checked == {p.relative_to(s/"collected").as_posix() for p in (s/"collected").rglob("*") if p.is_file()}
    runs = lines(r/"model/runs.jsonl")
    samples = lines(o/"samples.jsonl")
    assert runs == lines(o/"runs.jsonl")
    results = []
    for i, (row, q) in enumerate(zip(runs, load(o/"qualification.json")["requests"], strict=True)):
        name = f"{row['round']}-{row['arm']}-{row['prompt']}"
        output, log = r/"model"/(name+".json"), r/"model"/(name+".stderr")
        assert all(row[k] == v for k,v in load(output).items())
        pool = log.read_text().splitlines()
        assert "GEMMA_POOL mode=pinned members=3 poll=0 checked=3" in pool
        cpus = sorted(int(line.split("cpus=")[1]) for line in pool if line.startswith("GEMMA_POOL_WORKER "))
        timings = {k:row[k] for k in ("round","prompt","arm","shadow","prompt_ids","output_ids","delivered_hex","eog",
                                       "elapsed_s","ttft_s","prefill_s","wall_s","threads","batch_threads")}
        dma = []
        hooks = []
        decision_ids = []
        if row["arm"] == "head":
            for d in row["device"]["KHH_DMA"]:
                counters = {k:int(d[k]) for k in ("calls","rows","bytes","cycles","ports","flagged_calls")}
                lanes = [{k:int(d[k+str(p)]) for k in ("bytes","beats","rows","flags_or","flagged_calls")} for p in range(4)]
                dma.append(dict(phase=d["phase"], **counters, lanes=lanes))
            for h in row["device"]["KHH_HOOK"]:
                hooks.append(dict(phase=h["phase"], **{k:int(h[k]) for k in ("calls","certified","errors","checked","fallback")}))
            decision_ids = [int(z["token"]) for z in row["device"]["KHH_DECISION"] if z["phase"] != "warmup"]
        else:
            assert not row["device"] and not any(z.startswith("KHH_DMA ") for z in pool)
        results.append(dict(**timings, worker_cpus=cpus, poll=0, stdout_sha256=sha(output), stderr_sha256=sha(log),
                            head_dma=dma, head_hooks=hooks, head_decision_ids=decision_ids, quiet=q["quiet"],
                            noise=bracket(samples,row,i==0), competing_core_upper=q.get("competing_core_upper")))
    pins = load(s/"preflight-pins.json")
    by_name = {Path(k).name:v for k,v in pins.items()}
    assert len(pins) == len(by_name) and (o/"pre-pins.log").read_bytes()==(o/"post-pins.log").read_bytes()
    facts = {k:report[k] for k in ("original_restored","archive_sha256","requests","exact","scored_quiet","scored_total",
                                   "physical_scored_quiet","qualification","service_sha256","preload_busy_cores_0_2",
                                   "sensor_ranges","stats","holdout")}
    facts.update(kernel_release=report["kernel"].split()[2], libc_package=report["libc"].split()[-1],
                 input_sha256=by_name, transport_check_sha256="9c260b15ee87c788661f5e8fe84b5c7660a90b4b2f421eec1ee1cc7f09a55953",
                 full_replay_sha256=ORIGINAL, collected_files=len(checked), observer_samples=len(samples),
                 same_boot_as_gen3b=load(s/"initial.json")["boot"]==load(s.parents[1]/"gen3b-collection/terminal.json")["boot"],
                 workload_exit=0 if "Restored k26-starter-kits.bit.bin, benchmark exit=0" in
                 [j.get("MESSAGE") for j in load(s/"terminal.json")["journal"]] else None,
                 sensor_file_sha256=sha(o/"samples.jsonl"), request_file_sha256=sha(r/"model/runs.jsonl"),
                 request_noise_sha256=sha(o/"qualification.json"), terminal_file_sha256=sha(s/"terminal.json"),
                 fixture_passed=[f["pass"] and len(f["ports"])==4 for f in lines(r/"four-port-fixtures.jsonl")],
                 quiescence={tag:load(r/f"quiescence-{tag}.json") for tag in ("start","end")})
    return {"control.json":json.dumps(facts, sort_keys=True,indent=2)+"\n",
            "requests.jsonl":"".join(json.dumps(r, sort_keys=True,separators=(",",":"))+"\n" for r in results)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("collection", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.output:
        args.output.mkdir()
    for name,text in extract(args.collection.resolve()).items():
        if args.output:
            (args.output/name).write_text(text)
        else:
            assert (HERE/name).read_text() == text, name
    print("PASS collection archive, counter/input/quiet projections")
