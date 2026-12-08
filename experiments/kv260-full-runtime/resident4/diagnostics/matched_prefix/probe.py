"""Post-benchmark scalar img03 matched-prefix TOKEN probe. Never programs the board."""
import argparse
import fcntl
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import random
import re
import statistics
import struct
import subprocess
import sys
import time
from contextlib import ExitStack

HERE = Path(__file__).resolve()
UINT32 = 1 << 32
MODEL = "e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881"
RTL = "692b0fa99a6774530a119c5d3be207e87f4090b2"
PHYSICAL = "cb952992c6248db7253c5cc91efaf6c4eefbde1d"
ARCHIVE = "0577a0241a8a62dadc13ef2cddb6d5e16a38a6a51017a84aaf359b1c777909ec"
PINS = {
    "trial.py": "7a0834bc1355b5677c3d36a31f0e417faae85e8a4be56cd4e74fd08417c3b5f1",
    "board_state.py": "ba642629914c3d6016c620ef1af53028154803b9d5355d37fbba2e1e35eeee53",
    "bracket.py": "0e1970918a89f904df4e92416935e761dd913738ec25bb1300d9743d21bc6ea8",
    "runtime/runtime.py": "102956347853978dec7136c4fcf157bfb32d64a6b19a9e7a27b079a811c5587c",
    "runtime/profile.json": "8339f816542d5b71d83675c647e8e5dc0c7d7384d67be18e1c9df41f759bcf85",
    "oracles/ollama.json": "7b613736c5a13d3abbb8983e87661b55bb9f404a45558d3c5c19fea908593957",
    "oracles/holdout.json": "9d7d80868ab35f613b1b18cc8c60abf6de61f40c37f6ca6ed209fe8ac6992ecd",
}
REQUESTS = {
    "short": ([2, 818, 5279, 529, 7001, 563], 9079),
    "holdout": ([2, 236776, 7948, 11936, 2979, 684, 2307, 236761, 3026, 496, 38485,
                 15249, 506, 16590, 2307, 236764, 506, 7948, 7623], 506),
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def write(path, row):
    with path.open("x") as stream:
        json.dump(row, stream, indent=2, allow_nan=False)
        stream.write("\n")


def period_ns(clock, reference, rate):
    require(clock["name"] != reference["name"] and reference["name"] == "pl0_ref" and
            abs(clock["bd_hz"] - 125e6) <= 125000 and abs(reference["bd_hz"] - 100e6) <= 100000 and
            abs(clock["period_ns"] - 8) <= .02 and abs(reference["period_ns"] - 10) <= .02 and
            math.isclose(clock["frequency_mhz"], 1000 / clock["period_ns"], abs_tol=1e-6) and
            type(rate) is int and abs(rate - 100_000_000) <= 100000, "bad decoder/reference clock")
    return 1e9 / rate * clock["period_ns"] / reference["period_ns"]


def clock_read(fd):
    # Rewind debugfs seq_file to take a fresh live sample with the inherited read-only descriptor.
    os.lseek(fd, 0, os.SEEK_SET)
    with os.fdopen(os.dup(fd)) as stream:
        rates = [int(s.split()[4]) for s in stream if re.match(r"^\s*pl0_ref\s", s)]
    require(len(rates) == 1, "ambiguous reference clock")
    return rates[0]


def plan(seed, first_epoch):
    rng = random.Random(seed)
    entries = []
    names = list(REQUESTS)
    rng.shuffle(names)
    first = {name: bool(rng.getrandbits(1)) for name in names}
    # Each prompt has both within-pair orders. Interleave short and holdout.
    for block in range(4):
        for name in names:
            g = first[name] ^ bool(block % 2)
            entries.append(dict(name=name, block=block, order=[g, not g],
                                epochs=[first_epoch+2*len(entries), first_epoch+2*len(entries)+1]))
    require(0 < first_epoch and entries[-1]["epochs"][-1] <= 65535, "16-bit EPOCH range/wrap")
    return entries


def observe(base):
    class Observed(base):
        def _call(self, direction, index, packed):
            if index in (2, 3):
                self.command_wire = (index, packed, None)
            data = super()._call(direction, index, packed)
            if index in (2, 3):
                self.command_wire = (index, packed, data)
            if index == 4:
                self.fence_wire = data
            return data
    return Observed


def capture(engine, epoch, pos, token, gather):
    engine.command_wire = engine.fence_wire = None
    start = time.monotonic_ns()
    if pos is None:
        stats = engine.begin(epoch)
        returned = None
    else:
        returned, stats = engine.token(epoch, token, pos, gather)
    stop = time.monotonic_ns()
    index, request, reply = engine.command_wire
    return dict(ioctl_index=index, args=list(struct.unpack("<" + "I"*((len(request)-32)//4), request[:-32])),
                receipt=list(struct.unpack("<8I", reply[-32:])), quiet=list(struct.unpack("<4I", engine.fence_wire)),
                returned=returned, stats=stats, start_ns=start, end_ns=stop)


def validate(row, epoch, pos, ids, gather, expected, period):
    begin = pos is None
    status = 18 if begin else 10 if gather else 2
    count = 1 if begin else 545 if gather else 542
    pc = 0 if begin else count
    args = [epoch, 0] if begin else [epoch, ids[pos], pos, int(gather)]
    require(type(epoch) is int and 1 <= epoch <= 65535 and row["ioctl_index"] == (2 if begin else 3) and
            row["args"] == args, "actual ioctl opcode, epoch, prefix, position or gather mismatch")
    st, has, token, issued, retired, stale, cycles, last = row["receipt"]
    require([st, has, issued, retired, stale, last] == [status, int(gather), count, count, 0, pc] and
            row["quiet"] == [status, 3, 0, 1] and row["returned"] == (expected if gather else None) and
            token == (expected if gather else 0) and
            row["stats"] == dict(issued=count, retired=count, cycles=cycles, last_pc=pc), "bad receipt/output/fence")
    wall = row["end_ns"]-row["start_ns"]
    require(type(cycles) is int and 0 < cycles < UINT32 and math.isfinite(period) and period > 0 and
            0 < cycles * period <= wall < UINT32 * period, "clock, wrap or wall/busy inconsistency")
    return dict(C=cycles, W_ns=wall, busy_ns=cycles*period, outside_busy_ns=wall-cycles*period)


def delta(g, n):
    return {k: g[k]-n[k] for k in g}


def score(events, entry, reference_hz, period):
    ids, expected = REQUESTS[entry["name"]]
    require(len(events) == 2 * (len(ids)+3), "incomplete or extra pair records")
    metrics = {}
    prev = 0
    for i, gather in enumerate(entry["order"]):
        epoch = entry["epochs"][i]
        rows = events[i*(len(ids)+3):(i+1)*(len(ids)+3)]
        require(rows[0] == {"start_epoch": epoch, "pl0_hz": reference_hz} and
                rows[-1] == {"end_epoch": epoch, "pl0_hz": reference_hz}, "clock/epoch drift")
        m = []
        for p, row in enumerate(rows[1:-1], -1):
            require(row["start_ns"] >= prev, "nonmonotonic command intervals")
            prev = row["end_ns"]
            m.append(validate(row, epoch, None if p == -1 else p, ids, gather and p == len(ids)-1,
                              expected, period))
        metrics[gather] = m
    require(len(metrics) == 2 and entry["epochs"][1] == entry["epochs"][0]+1, "duplicate arm/epoch")
    diffs = [delta(g, n) for g, n in zip(metrics[True], metrics[False], strict=True)]
    return dict(**entry, prefix_ids=ids, first_expected_output=expected, decoder_period_ns=period,
                target_position=len(ids)-1, nongather_target=metrics[False][-1], gather_target=metrics[True][-1],
                target_gather_minus_nongather=diffs[-1], begin_difference=diffs[0],
                earlier_TOKEN_differences=diffs[1:-1])


def child(bundle, name, start_epoch, gather_first, clock_fd):
    require(os.geteuid() != 0 and sorted(os.sched_getaffinity(0)) == [0,1,2], "wrong child identity/affinity")
    rt = load("gd4_runtime", bundle/"runtime/runtime.py")
    def emit(row):
        print(json.dumps(row, allow_nan=False), flush=True)
    ids, expected = REQUESTS[name]
    clocks = json.loads((bundle/"physical-receipt.json").read_bytes())["physical"]
    rate = clock_read(clock_fd)
    period = period_ns(clocks["decoder_clock"], clocks["pl0_clock"], rate)
    with ExitStack() as stack:
        engine = observe(rt.PhysicalBackend)(bundle/"arenas.json", stack)
        require(engine.loaded_bytes == 289212928, "immutable upload incomplete")
        for epoch, treatment in zip([start_epoch, start_epoch+1], [gather_first, not gather_first], strict=True):
            before = clock_read(clock_fd)
            emit(dict(start_epoch=epoch, pl0_hz=before))
            require(before == rate, "clock drift before arm")
            for idx, token in enumerate([None, *ids], -1):
                pos = None if idx == -1 else idx
                gather = treatment and pos == len(ids)-1
                try:
                    row = capture(engine, epoch, pos, token, gather)
                except (OSError, ValueError) as error:
                    failure = dict(failed_epoch=epoch, position=pos, message=str(error))
                    if engine.command_wire is not None:
                        index, request, reply = engine.command_wire
                        failure.update(ioctl_index=index, request_hex=request.hex(),
                                       reply_hex=reply.hex() if reply is not None else None)
                    if engine.fence_wire is not None:
                        failure["quiet_hex"] = engine.fence_wire.hex()
                    emit(failure)
                    raise
                emit(row)
                validate(row, epoch, pos, ids, gather, expected, period)
            after = clock_read(clock_fd)
            emit(dict(end_epoch=epoch, pl0_hz=after))
            require(after == rate, "clock drift after arm")


def run(a):
    import shutil
    entries = plan(a.seed, a.first_epoch)
    bundle, cohort, out = a.bundle.resolve(strict=True), a.cohort.resolve(strict=True), a.out
    # Pre-existing, owner-verified deployment. Refuse writable parents before privileged module imports.
    for path in (bundle, *bundle.parents):
        st = path.stat()
        require(st.st_uid == 0 and not st.st_mode & 0o022, "unsealed bundle parent")
    require(os.geteuid() == 0 and bundle.parent == Path("/var/lib/kv260-ffn4"), "expected sealed board bundle")
    for path in bundle.rglob("*"):
        st = path.lstat()
        require(not path.is_symlink() and (path.is_file() or path.is_dir()) and st.st_uid == 0 and
                not st.st_mode & 0o022, "unsealed bundle member")
    require(all(digest(bundle/k) == v for k, v in PINS.items()), "changed module/profile/oracle")
    for path in (cohort, cohort/"bracket-manifest.json", cohort/"candidate.json", cohort/"before.json",
                 cohort/"after.json", cohort/"bracket-results.json", cohort/"rollback.log"):
        st = path.lstat()
        require(not path.is_symlink() and st.st_uid == 0 and not st.st_mode & 0o022, "untrusted cohort")
    trial = load("trial", bundle/"trial.py")
    bracket = load("bracket", bundle/"bracket.py")
    rt = load("runtime", bundle/"runtime/runtime.py")
    manifest = trial.read(cohort/"bracket-manifest.json")
    suite_sha = digest(bundle/"SHA256SUMS")
    require(manifest["package_sha256"] == suite_sha and manifest["model_sha256"] == rt.PROFILE["model_sha256"] == MODEL
            and trial.read(cohort/"bracket-results.json") == bracket.summarize(trial, cohort) and
            any("restored k26-starter-kits.bit.bin, workload_rc=0" in line for line in
                (cohort/"rollback.log").read_text().splitlines()), "completed benchmark/rollback required")
    subprocess.run(["/usr/bin/sha256sum", "--strict", "--quiet", "-c", "SHA256SUMS"], cwd=bundle, check=True)
    require(bracket.host_id(rt, trial) == manifest["host"], "benchmark boot or environment changed")
    if a.admit_only:
        return
    with ExitStack() as stack:
        lockpath = Path("/run/lock/kv260-pulse-counter.lock")
        lease = (stack.enter_context(lockpath.open("a")) if a.lease_fd is None else
                 stack.enter_context(os.fdopen(os.dup(a.lease_fd), "a")))
        require(os.path.samestat(os.fstat(lease.fileno()), lockpath.stat()), "wrong board lease fd")
        fcntl.flock(lease.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        live = trial.live(rt)
        require(live == trial.read(cohort/"candidate.json")["identity"] and
                bracket.host_id(rt, trial) == manifest["host"], "wrong live candidate/host")
        require(Path("/proc/device-tree/fpga-full/firmware-name").read_bytes().rstrip(b"\0").decode()
                == trial.BIT.name, "wrong resident firmware")
        trial.quiet(rt, "execute")
        physical = trial.read(bundle/"physical-receipt.json")
        src, clocks = physical["source"], physical["physical"]
        require((src["physical_commit"], src["rtl_commit"], src["archive_sha256"]) == (PHYSICAL, RTL, ARCHIVE),
                "wrong frozen source")
        hz = live["pl0_ref_hz"]
        period = period_ns(clocks["decoder_clock"], clocks["pl0_clock"], hz)
        for name, (ids, expected) in REQUESTS.items():
            _, oracle = trial.oracle(name)
            require(oracle["prompt_ids"] == ids and oracle["output_ids"][0] == expected, "changed oracle prefix")
        out.mkdir(parents=False, exist_ok=False)
        write(out/"plan.json", dict(plan=entries, seed=a.seed, live=live, host=manifest["host"],
             model_sha256=MODEL, package_sha256=suite_sha, pins=PINS, rtl=RTL, physical=PHYSICAL, archive=ARCHIVE,
             script_sha256=digest(HERE), physical_receipt_sha256=digest(bundle/"physical-receipt.json"),
             module_sha256=digest(bundle/"gde1_ffn4.ko"), clock_receipt=clocks["decoder_clock"],
             pl0_receipt=clocks["pl0_clock"], decoder_period_ns=period, requests=REQUESTS,
             benchmark_results_sha256=digest(cohort/"bracket-results.json"), scope="post-benchmark diagnostic"))
        clk = stack.enter_context(open("/sys/kernel/debug/clk/clk_summary", "rb"))
        scores = []
        for n, entry in enumerate(entries):
            before = trial.host.wait_quiet()
            require(bracket.host_id(rt, trial) == manifest["host"] and clock_read(clk.fileno()) == hz,
                    "pre-pair environment drift")
            tag = f"pair-{n:02d}"
            write(out/(tag+"-before.json"), before)
            command = [shutil.which("setpriv"), "--reuid=nobody", "--regid=nogroup", "--clear-groups",
                       "--no-new-privs", "--bounding-set=-all,+sys_rawio", "--inh-caps=-all,+sys_rawio",
                       "--ambient-caps=-all,+sys_rawio", shutil.which("taskset"), "-c", "0-2", "/usr/bin/python3",
                       "-I", "-B", str(HERE), "_child", str(bundle), entry["name"], str(entry["epochs"][0]),
                       str(int(entry["order"][0])), str(clk.fileno())]
            raw = out/(tag+".jsonl")
            with raw.open("x") as stream, (out/(tag+".stderr")).open("x") as err:
                subprocess.run(command, check=True, stdout=stream, stderr=err, pass_fds=(clk.fileno(),),
                               env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C", "HOME": "/nonexistent"},
                               timeout=240)
            write(out/(tag+"-after.json"), trial.host.quiet())
            require(bracket.host_id(rt, trial) == manifest["host"] and clock_read(clk.fileno()) == hz,
                    "post-pair environment drift")
            measured = score([json.loads(s) for s in raw.read_text().splitlines()], entry, hz, period)
            write(out/(tag+"-score.json"), measured)
            scores.append(measured)
        trial.quiet(rt, "execute")
        for name in REQUESTS:
            ds = [s["target_gather_minus_nongather"] for s in scores if s["name"] == name]
            write(out/(name+"-summary.json"), {k: {"samples": [d[k] for d in ds],
                  "median": statistics.median(d[k] for d in ds)} for k in ds[0]})


if __name__ == "__main__":
    if sys.argv[1:2] == ["_child"]:
        child(Path(sys.argv[2]), sys.argv[3], int(sys.argv[4]), bool(int(sys.argv[5])), int(sys.argv[6]))
    else:
        p = argparse.ArgumentParser(description=__doc__)
        for key in ("bundle", "cohort", "out"):
            p.add_argument("--"+key, type=Path, required=True)
        p.add_argument("--admit-only", action="store_true", help="verify prior bracket, boot and sealed files without device access")
        p.add_argument("--first-epoch", type=int, default=30000)
        p.add_argument("--seed", type=int, default=41003)
        p.add_argument("--lease-fd", type=int, help="already-held FD for the canonical board lease")
        run(p.parse_args())
