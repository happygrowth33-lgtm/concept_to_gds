"""Sealed FFN4 board runner. Every child is exec'd with a sanitized environment."""
import fcntl
import importlib.util
import json
import os
import re
import statistics
import struct
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = "kv260-gemma-resident-ffn4-m4-rl1"
BIT = HERE / "firmware" / (APP + ".bit.bin")
DTBO = BIT.with_name(APP + ".dtbo")
NODE = "/fragment@1/__overlay__/gemma-decoder@a0800000"
ROM = "c5d443cf226155362ddb5c71faf1a9a590ef8e4ff3f2446bc75ad4acbe0450a4"
GEOMETRY = "482648fbe38d845091225d5c99dda747f7bc29d72afc26e60ddd7846ce6dcadc"


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


host = module("board_state", HERE / "board_state.py")
require = host.require


def read(p):
    return json.loads(p.read_bytes())


def write(p, data):
    with p.open("x") as f:
        json.dump(data, f, indent=2, allow_nan=False)
        f.write("\n")


def identity(rt):
    receipt = read(HERE / "physical-receipt.json")
    h = rt.digest(BIT)
    require(receipt["scope"] == "verified-physical-run" and
            receipt["source"]["geometry_sha256"] == rt.GEOMETRY == GEOMETRY and
            receipt["source"]["roms"]["deck.hex"] == rt.ROM["sha256"] == ROM and
            h == receipt["payload"]["bitstream_bin_sha256"] and
            any(r["bitstream_sha256"] == h and
                r["verification_evidence_sha256"] == rt.digest(HERE / "physical-receipt.json")
                for r in read(HERE / "runtime/release-allowlist.json")["releases"]),
            "physical package binding mismatch")
    return {"nexus,bitstream-sha256": h, "nexus,geometry-sha256": GEOMETRY, "nexus,rom-sha256": ROM,
            "compatible": rt.LINUX["compatible"], "status": "okay", "clock-names": "pl0_ref"}


def preflight(rt):
    props = identity(rt)
    def get(path, prop, fmt="s"):
        return subprocess.check_output(["fdtget", "-t", fmt, DTBO, path, prop], text=True).strip()
    for k, v in props.items():
        require(get(NODE, k) == v, "DT property " + k)
    afi = "/fragment@1/__overlay__/afi-gemma-resident"
    require(get("/fragment@0/__overlay__", "firmware-name") == BIT.name and
            get(NODE, "reg", "x") == "0 a0800000 0 10000" and get(NODE, "clocks", "x") == "ffffffff 47" and
            NODE+":clocks:0" in get("/__fixups__", "zynqmp_clk").split() and
            get(afi, "config-afi", "u") == "4 0 5 0 6 0 7 0 8 0 9 0 10 0 11 0" and
            get(afi, "compatible") == "xlnx,afi-fpga", "compiled DT interface mismatch")
    rt.read_deck(HERE / "runtime/deck.json")
    return props


def live(rt):
    props = identity(rt)
    misc = Path("/sys/class/misc") / Path(rt.LINUX["device"]).name / "device"
    dt = (misc / "of_node").resolve(strict=True)
    require(dt.name == "gemma-decoder@a0800000" and
            (misc / "driver/module").resolve(strict=True).name == rt.LINUX["module"], "unexpected binding")
    for k, v in props.items():
        require((dt / k).read_bytes() == v.encode()+b"\0", "live DT property " + k)
    require((dt/"reg").read_bytes() == struct.pack(">4I", 0, 0xa0800000, 0, 0x10000), "wrong live aperture")
    afis = [p for p in Path("/sys/bus/platform/devices").iterdir()
            if (p / "of_node").resolve().name == "afi-gemma-resident"]
    require(len(afis) == 1 and (afis[0]/"driver").resolve(strict=True).name == "afi-fpga" and
            (afis[0]/"of_node/config-afi").read_bytes() == struct.pack(">16I", *(v for i in range(4,12) for v in (i,0))),
            "live AFI binding mismatch")
    return {**props, "pl0_ref_hz": host.clock_rate(), "routed_decoder_clock":
            read(HERE / "physical-receipt.json")["physical"]["decoder_clock"]}


def quiet(rt, mode):
    with open(rt.LINUX["device"], "rb", buffering=0) as dev:
        def query(index, fmt):
            n = struct.calcsize(fmt)
            b = bytearray(n)
            fcntl.ioctl(dev.fileno(), (2 << 30) | (n << 16) | (ord("G") << 8) | (0x40+index), b, True)
            return struct.unpack(fmt, b)
        info = query(0, rt.INFO_FORMAT)
        status, fence, pending, idle = query(4, "<4I")
        require(info[:2] == (2, 0x47444501) and info[24].hex() == GEOMETRY and info[25].hex() == ROM and
                idle == 1 and not pending and not status & 1 and fence in (1,3), "unsafe GD4 state")
        if mode == "execute":
            rt.check_info(info)
        return {"status": status, "fence": fence, "pending": pending, "idle": idle,
                "approved": info[23], "executable": info[5], "loaded_mask": info[15]}


def oracle(name):
    raw = (read(HERE / "oracles/holdout.json") if name == "holdout" else
           read(HERE / "oracles/ollama.json")["prompts"][name])
    answer = raw["response"]
    ctx = answer["context"]
    require(answer["eval_count"] == 16 and answer["done_reason"] == "length" and
            len(ctx) == answer["prompt_eval_count"] - 1 + 16, "oracle lengths")
    return raw["request"]["prompt"], {"prompt_ids": [2]+ctx[:-16], "output_ids": ctx[-16:],
                                    "delivered_hex": answer["response"].encode().hex(), "eog": False}


def physical(rt, name, epoch):
    # Preserve raw driver receipts from the existing runtime's checked buffers.
    class Observed(rt.PhysicalBackend):
        def _call(self, direction, index, packed):
            data = super()._call(direction, index, packed)
            if index in (2, 3):
                receipts.append(list(struct.unpack("<8I", data[-32:])))
            elif index == 1:
                arena, _, size, _ = struct.unpack_from("<4I", packed)
                staged[arena] = staged.get(arena, 0) + size
            elif index == 4:
                fences.append(list(struct.unpack("<4I", data)))
            return data
    receipts, fences, commands, staged = [], [], [], {}
    prompt, _ = oracle(name)
    cold = time.monotonic_ns()
    with ExitStack() as stack:
        engine = Observed(HERE / "arenas.json", stack)
        vocab = rt.Vocabulary(HERE / "runtime/libresident.so", HERE / "model.gguf", False)
        stack.callback(vocab.close)
        engine.begin(epoch - 1)
        engine.token(epoch - 1, 2, 0, True)  # Same BOS forward (including logits) as control; discard.
        require(len(receipts) == 2 and receipts[-1][3:6] == [545,545,0], "BOS warmup failed")
        warm = receipts[:]
        receipts.clear()
        fences.clear()
        start = time.monotonic_ns()
        ids, tokens, pieces, first, eog = rt.deliver(vocab, engine, prompt, 16, epoch, commands.append)
        end = time.monotonic_ns()
        require(first, "no delivered token")
        return {"prompt_ids": ids, "output_ids": tokens, "delivered_hex": pieces, "eog": eog,
                "ttft_s": (first-start)/1e9, "elapsed_s": (end-start)/1e9,
                "cold_setup_s": (start-cold)/1e9, "cold_through_final_s": (end-cold)/1e9,
                "cpu_numeric_backend": False, "staged": staged, "raw_command_receipts": receipts,
                "quiet_after_command": fences, "commands": commands, "bos_warmup_receipts": warm,
                "host_affinity": sorted(os.sched_getaffinity(0))}


def audit(physical, expected, epoch):
    for k, v in expected.items():
        require(physical[k] == v, "physical oracle mismatch: " + k)
    require(physical["cpu_numeric_backend"] is False and physical["staged"] ==
            {"1": 106536960, "2": 223744, "3": 178257920, "6": 4194304}, "staging or host fallback")
    ins = expected["prompt_ids"] + expected["output_ids"][:-1]
    first = len(expected["prompt_ids"])-1
    counts = [1] + [542]*first + [545]*16
    receipts = physical["raw_command_receipts"]
    require(len(receipts) == len(counts), "missing receipt")
    cycles = 0
    for i, (row, code, quiet_row, cmd) in enumerate(zip(receipts, counts, physical["quiet_after_command"],
                                                        physical["commands"], strict=True)):
        gather = i > first
        status, has, token, issued, retired, stale, ticks, pc = row
        require(issued == retired == code and stale == 0 and ticks > 0 and pc == (code if i else 0) and
                status == (18 if i == 0 else 10 if gather else 2) and has == int(gather) and
                quiet_row == [status, 3, 0, 1] and cmd["epoch"] == epoch and cmd["issued"] == issued and
                cmd["retired"] == retired and cmd["cycles"] == ticks and cmd["last_pc"] == pc,
                f"driver receipt or drained/published fence at step {i}")
        if i:
            require(cmd["command"] == "TOKEN" and cmd["position"] == i-1 and cmd["input"] == ins[i-1] and
                    cmd["gather"] is gather and (not gather or token == expected["output_ids"][i-first-1]) and
                    cmd["output"] == (token if gather else None), f"wrong command at position {i-1}")
        else:
            require(cmd["command"] == "BEGIN", "missing BEGIN")
        cycles += ticks
    return {"expected_ffn4_read_bytes": len(ins)*18*4178608,
            "expected_ffn4_commands": len(ins)*18,
            "issued": sum(counts), "retired": sum(counts), "stale": 0, "cycles": cycles,
            "uploaded_immutable_bytes": sum(physical["staged"].values()), "axi_beat_counters": None}


def rates(row):
    ttft, elapsed = row["ttft_s"], row["elapsed_s"]
    require(0 < ttft < elapsed, "wrong request timing")
    return {"prompt_to_final_tok_s": 16/elapsed, "post_first_decode_tok_s": 15/(elapsed-ttft), "ttft_s": ttft}


def run_child(arm, name, epoch, logs):
    require(arm in ('physical', 'control', 'khh2'), 'unknown measurement arm')
    physical_arm = arm == "physical"
    cap = "-all,+sys_rawio" if physical_arm else "-all"
    command = ["setpriv", "--reuid=nobody", "--regid=nogroup", "--clear-groups", "--no-new-privs",
               "--bounding-set="+cap, "--inh-caps="+cap, "--ambient-caps="+cap, "taskset", "-c", "0-2"]
    env = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C", "HOME": "/nonexistent"}
    if physical_arm:
        command += ["/usr/bin/python3", "-I", "-B", str(HERE/"trial.py"), "physical", name, str(epoch)]
        env.update(LD_LIBRARY_PATH=str(HERE/"runtime"))
    else:
        env.update(GEMMA_POOL="pinned", GEMMA_POLL="0", GEMMA_BATCH_THREADS="3",
                   GEMMA_UBATCH="128", GEMMA_FLASH="auto", GEMMA_SAMPLER="neon")
        if arm == "khh2":
            # Restrict the incumbent hook to the unprivileged final client.
            command += ["/usr/bin/env", "LD_LIBRARY_PATH="+str(HERE/"khh2/lib"),
                        "LD_PRELOAD="+str(HERE/"khh2/lib/libkhh2_user.so"), "KHH_ENABLE=1", "KHH_VERIFY=0"]
        else:
            env["LD_LIBRARY_PATH"] = str(HERE/"control")
        command += [str(HERE/"control/affinity_client"), str(HERE/"model.gguf"), "3", oracle(name)[0], "16"]
    start = time.monotonic_ns()
    stdout, stderr = logs.with_suffix(".json"), logs.with_suffix(".stderr")
    samples = []
    with stdout.open("x") as out, stderr.open("x") as err, subprocess.Popen(command, env=env, cwd=HERE,
             stdout=out, stderr=err) as child:
        try:
            previous = host.child_window(child.pid)
            while child.poll() is None:
                try:
                    child.wait(timeout=.8)
                except subprocess.TimeoutExpired:
                    pass
                current = host.child_window(child.pid)
                sample = host.state()
                if current and previous and current[2]-previous[2] >= .7:
                    external = host.external_busy(previous, current)
                    sample["external_busy_cores_0_2"] = external
                    samples.append(sample)
                    host.window(external <= .15, f"competing work during request: {external:.3f} cores")
                else:
                    samples.append(sample)
                previous = current
                require(time.monotonic_ns()-start < 180e9, "request timed out")
        except BaseException:
            child.kill()
            write(logs.with_suffix(".diagnostic.json"), samples)
            raise
        require(child.returncode == 0, "child failed, see " + str(stderr))
    end = time.monotonic_ns()
    result = read(stdout)
    for k,v in oracle(name)[1].items():
        require(result[k] == v, f"{arm} oracle mismatch on {k}")
    if physical_arm:
        require(result["host_affinity"] == [0,1,2], "resident host affinity drift")
        counters = audit(result, oracle(name)[1], epoch)
    else:
        raw = stderr.read_text()
        workers = re.findall(r"^GEMMA_POOL_WORKER tid=(\d+) main=\d cpus=(\d+)$", raw, re.M)
        require(result["threads"] == 3 and sorted(n for _,n in workers) == ["0","1","2"] and
                "GEMMA_POOL mode=pinned members=3 poll=0 checked=3" in raw and (arm == "khh2" or "KHH_DMA" not in raw),
                "control worker affinity, polling or backend")
        counters = {"observed_control_workers": workers}
        if arm == 'khh2':
            bracket = module("gd4_bracket", HERE/"bracket.py")
            counters["head"] = bracket.audit_khh2(raw, result["output_ids"])
    return {"request": rates(result), "process_wall_s": (end-start)/1e9, "samples": samples, **counters}


def system_libraries(rt):
    root = Path("/lib/aarch64-linux-gnu")
    return {name: {"path": str((root/name).resolve(strict=True)), "sha256": rt.digest(root/name)}
            for name in ("libc.so.6", "libm.so.6")}


def measure(rt, out):
    manifest = {"identity": live(rt), "board": host.state(), "suite_sha256": rt.digest(HERE/"SHA256SUMS"),
                "sampling": "3 interleaved pairs per prompt, alternating arm order; medians per prompt",
                "control_hashes": {p.name: rt.digest(p) for p in sorted((HERE/"control").iterdir())},
                "timing_boundaries": {
                    "prompt_to_final": "16 delivered tokens / time from before tokenization through final token bytes",
                    "post_first_decode": "15 later tokens / time after the first token bytes through the last",
                    "cold_setup": "physical child begins arena allocation/upload, opens vocabulary and runs BOS through request start",
                    "cold_through_final": "physical cold_setup plus request time",
                    "process_wall": "both arms include child startup, BOS warmup, request, teardown and parent observation",
                },
                "control": "three prefill/decode workers individually pinned to CPUs 0-2, no polling",
                "warmup": "one synchronized BOS forward before each timed request; discard KV via clear/new epoch",
                "physical": "vocabulary-only host; full decoder on PL; only GD4 exposes command/fence counters",
                "prompts": {n: oracle(n) for n in ("short","storage","holdout")}, "generated_tokens": 16}
    manifest["system_libraries"] = system_libraries(rt)
    manifest["os_release"] = Path("/etc/os-release").read_text()
    write(out/"manifest.json", manifest)
    pairs = []
    for rnd in range(3):
        for idx, name in enumerate(("short","storage","holdout")):
            order = ["control","physical"] if (rnd+idx)%2 == 0 else ["physical","control"]
            for attempt in range(3):
                epoch = 2 + 2*((rnd*3+idx)*3+attempt)
                pair = {"round": rnd+1, "name": name, "order": order, "attempt": attempt+1}
                tag = f"{rnd+1}-{name}-a{attempt+1}"
                try:
                    for arm in order:
                        host.window(system_libraries(rt) == manifest["system_libraries"], "system library drift")
                        before = host.wait_quiet()
                        host.window(before["boot"] == manifest["board"]["boot"] and
                                    host.clock_rate() == manifest["identity"]["pl0_ref_hz"], "host/PL clock drift")
                        result = run_child(arm, name, epoch, out/(tag+"-"+arm))
                        pair[arm] = {"before": before, "after": host.quiet(), **result}
                        host.window(system_libraries(rt) == manifest["system_libraries"], "system library drift")
                except host.WindowDrift as exc:
                    write(out/(tag+"-diagnostic.json"), {**pair, "reason": str(exc)})
                    if attempt == 2:
                        raise
                    continue
                write(out/(tag+"-pair.json"), pair)
                pairs.append(pair)
                break
    aggregates = {}
    for name in ("short","storage","holdout"):
        rows = [p for p in pairs if p["name"] == name]
        aggregates[name] = {arm: {k: statistics.median(p[arm]["request"][k] for p in rows)
                            for k in ("prompt_to_final_tok_s","post_first_decode_tok_s","ttft_s")}
                            for arm in ("control","physical")}
    write(out/"results.json", {
        "pairs": len(pairs), "medians": aggregates,
        "model_sha256": rt.PROFILE["model_sha256"],
        "baseline": {"kind": "same-image CPU-only affinity_client", "files": manifest["control_hashes"],
                     "prefill_workers": 3, "decode_workers": 3, "cpu_ids": [0,1,2], "poll": 0},
        "candidate": {"kind": "physical GDE1 FFN4", "identity": manifest["identity"]},
        "incumbent_comparison": {"name": "KHH2 physical incumbent", "adjacent_run": None,
                                 "promotion_against_incumbent": "unmeasured"},
        "timing_boundaries": manifest["timing_boundaries"],
        "per_port_measured_axi_bytes": None,
    })


def main(argv):
    rt = module("gd4_runtime", HERE / "runtime/runtime.py")
    action = argv[0]
    if action == "measure":
        measure(rt, Path(argv[1]))
        return
    if action == "preflight":
        result = preflight(rt)
    elif action == "live":
        result = live(rt)
    elif action == "quiet":
        result = quiet(rt, argv[1])
    elif action == "physical":
        result = physical(rt, argv[1], int(argv[2]))
    else:
        raise ValueError("unknown action")
    print(json.dumps(result, allow_nan=False))


if __name__ == "__main__":
    main(sys.argv[1:])
