"""Two-prompt, three-image bracket for a separately qualified img03 release."""

import json
import statistics
import struct
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROMPTS = ("short", "storage")
BLOCKS = ("before", "candidate", "after")
KHH2 = "kv260-head4"
SYSTEM = {
    "libc.so.6": "00da885fa75663f9c2463eac537c041b71716674cab7d7e8d5ab9b9d1f93b636",
    "libm.so.6": "a3f650e70ff4a897ba4b2c1e18ce4bed425561eb4f03c1ef7f3ddc9131d7e879",
    "ld-linux-aarch64.so.1": "3213b75b3e2a415ab89f3b73644d6c12cdecc6f04269c09281137b9aaaa0cbc4",
}
# Source paths relative to the original board staging directory. Verify after copying.
INPUTS = {
    "firmware/kv260-head4.bit.bin": (
        "dma-evolve-v1/package/kv260-head4/kv260-head4.bit.bin",
        "baccdc8b192613ff22e19d579073371e015ceebf1e1f1e844b13ecd6c9990c9d",
    ),
    "firmware/kv260-head4.dtbo": (
        "dma-evolve-v1/package/kv260-head4/kv260-head4.dtbo",
        "1a737e9cb5748f62c3cc9a60f7a756dd4635366d5a7f84984e10840b7b9f173e",
    ),
    "firmware/shell.json": (
        "dma-evolve-v1/package/kv260-head4/shell.json",
        "870c32038d56a0b9ed3bba84c4ce3e458327304568a08d37be7343a78cb1944b",
    ),
    "khh2.ko": (
        "bulk-v1/fullhead4/driver/khh2.ko",
        "730307f2790887bd162844726ac73b314bf4fb201581b38d230c79fd1790d45d",
    ),
    "khb_quiescent": (
        "bulk-v1/driver/khb_quiescent",
        "cb01d2d08ab8d97f94e0a71812fa34eca971317a37a9cc65038ea3e23c58d7ad",
    ),
    "lib/libkhh2_user.so": (
        "bulk-v1/libkhh2_user.so",
        "76536fe6700bbae8c75e7a017529a48264a71de90ee99af37cd7699630dfabca",
    ),
    "lib/libggml-base.so": (
        "bulk-v1/khh2/libggml-base.so",
        "fb052f040b8576ab2b48dc71d804416041a0d366918baf6f073ebfcbb4f6ea1f",
    ),
    "lib/libggml.so": (
        "bulk-v1/khh2/libggml.so",
        "0758b3beb6eb627fafd8c0c188c54d3e14b268355480f4c7b36e057e7cb27130",
    ),
    "lib/libggml-cpu.so": (
        "bulk-v1/khh2/libggml-cpu.so",
        "f245d9aaf58f9b977b5e2db1fb004fa5c8f16782adb5fcb8ec58db140efe4fd0",
    ),
    "lib/libllama.so": (
        "bulk-v1/khh2/libllama.so",
        "54b95d6b179e49514b2ae09bdc4de1ebd07468d975c7a1330b5fa9e67e710d99",
    ),
}


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def audit_khh2(raw, expected):
    records = {}
    for tag in ("KHH_STAGE", "KHH_HOOK", "KHH_DMA", "KHH_DECISION"):
        records[tag] = [
            dict(field.split("=", 1) for field in row.split()[1:])
            for row in raw.splitlines()
            if row.startswith(tag + " ")
        ]
    (stage,) = records["KHH_STAGE"]
    require(
        [int(stage[k]) for k in ("unique_weight_bytes", "layout_bytes", "allocated_bytes", "ports")]
        == [178257920, 178260672, 184549376, 4]
        and [stage["weight_xor" + str(i)] for i in range(4)] == ["24a91349", "588fd2c3", "edbff11b", "eca2dde6"],
        "wrong KHH2 four-port weight layout",
    )
    for tag in ("KHH_HOOK", "KHH_DMA"):
        require(len(records[tag]) == 3, "phase count " + tag)
    for phase, n in [("warmup", 1), ("prefill", 1), ("decode", 15)]:
        (hook,) = [r for r in records["KHH_HOOK"] if r["phase"] == phase]
        (dma,) = [r for r in records["KHH_DMA"] if r["phase"] == phase]
        require(
            [int(hook[k]) for k in ("calls", "certified", "fallback", "errors", "checked")] == [n, n, 0, 0, 0],
            "unverified or fallback KHH2 inference",
        )
        require(
            int(dma["cycles"]) > 0
            and [int(dma[k]) for k in ("calls", "ports", "bytes", "rows")] == [n, 4, n * 178260672, n * 262144],
            "KHH2 DMA totals",
        )
        for i in range(4):
            require(
                [int(dma[k + str(i)]) for k in ("bytes", "beats", "rows", "flagged_calls", "flags_or")]
                == [n * 44565168, n * 2785323, n * 65536, 0, 0],
                "KHH2 per-port counters",
            )
    decisions = records["KHH_DECISION"]
    require(
        all(
            int(r["first"]) == int(r["token"])
            and int(r["radius_q40"]) >= 0
            and int(r["lead_q40"]) - int(r["runner_q40"]) > 2 * int(r["radius_q40"])
            for r in decisions
        ),
        "KHH2 uncertified decision margin",
    )
    require(
        [r["phase"] for r in decisions] == ["warmup", "prefill"] + ["decode"] * 15
        and [int(r["token"]) for r in decisions[1:]] == expected,
        "KHH2 token decisions",
    )
    return records


def host_id(rt, trial):
    root = Path("/lib/aarch64-linux-gnu")
    libs = {name: rt.digest(root / name) for name in SYSTEM}
    require(libs == SYSTEM, "system libraries differ from the frozen .18 profile")
    board = trial.host.state()
    return {k: board[k] for k in ("boot", "kernel", "board", "governor_freq_khz")} | {
        "os_release": Path("/etc/os-release").read_text(),
        "system_libraries": libs,
        "pl0_ref_hz": trial.host.clock_rate(),
    }


def qualified(rt, trial, earlier):
    manifest = trial.read(earlier / "manifest.json")
    result = trial.read(earlier / "results.json")
    require(
        manifest["board"]["boot"] == trial.host.state()["boot"]
        and manifest["system_libraries"] == trial.system_libraries(rt)
        and manifest["identity"]["pl0_ref_hz"] == trial.host.clock_rate(),
        "qualification boot or system libraries differ",
    )
    require(
        manifest["suite_sha256"] == rt.digest(HERE / "SHA256SUMS")
        and manifest["identity"] == result["candidate"]["identity"]
        and manifest["identity"]["nexus,bitstream-sha256"] == rt.digest(trial.BIT)
        and result["model_sha256"] == rt.PROFILE["model_sha256"]
        and result["pairs"] == 9
        and set(result["medians"]) == {"short", "storage", "holdout"}
        and "restored k26-starter-kits.bit.bin, workload_rc=0"
        in (earlier / "rollback.log").read_text().splitlines(),
        "same sealed package must pass original three-prompt qualification and rollback",
    )
    return {
        "manifest_sha256": rt.digest(earlier / "manifest.json"),
        "results_sha256": rt.digest(earlier / "results.json"),
        "rollback_sha256": rt.digest(earlier / "rollback.log"),
    }


def incumbent_live(rt, trial):
    node = Path("/sys/class/misc/kv260-hp-bench/device")
    dt = (node / "of_node").resolve(strict=True)
    require(
        (node / "driver/module").resolve(strict=True).name == "khh2"
        and dt.name == "hp-bench@a0020000"
        and (dt / "compatible").read_bytes() == b"nexus,kv260-hp-bench-1.0\0"
        and (dt / "reg").read_bytes() == struct.pack(">4I", 0, 0xA0020000, 0, 4096),
        "KHH2 live module or device tree",
    )
    afis = [
        p for p in Path("/sys/bus/platform/devices").iterdir() if (p / "of_node").resolve().name == "afi-head4"
    ]
    require(
        len(afis) == 1
        and (afis[0] / "driver").resolve(strict=True).name == "afi-fpga"
        and (afis[0] / "of_node/config-afi").read_bytes() == struct.pack(">8I", 4, 0, 6, 0, 8, 0, 10, 0),
        "KHH2 AFI",
    )
    q = json.loads(subprocess.check_output([HERE / "khh2/khb_quiescent"]))
    require(
        q["pending"] == 0
        and q["quiescent"] == 1
        and not q["status"] & 1
        and q["pl0_ref_hz"] == trial.host.clock_rate(),
        "incumbent DMA or clock",
    )
    return {
        "firmware": KHH2,
        "identity": {n: v for n, (_, v) in INPUTS.items()},
        "quiescence": q,
        "fabric_hz_from_routed_mmcm_ratio": q["pl0_ref_hz"] * 2,
    }


def pair_rates(rows):
    require(set(rows) == set(PROMPTS), "both prompts required")
    times = [r["request"] for r in rows.values()]
    return {
        "prompt_to_final_tok_s": 32 / sum(16 / x["prompt_to_final_tok_s"] for x in times),
        "post_first_decode_tok_s": 30 / sum(15 / x["post_first_decode_tok_s"] for x in times),
    }


def summarize(trial, out):
    blocks = {b: trial.read(out / (b + ".json")) for b in BLOCKS}
    base = trial.read(out / "bracket-manifest.json")
    for name, b in blocks.items():
        require(
            b["phase"] == name and b["host"] == base["host"] and len(b["rounds"]) == 3,
            "incomplete or drifting bracket",
        )
    require(
        all(b["start_ns"] < b["end_ns"] for b in blocks.values())
        and blocks["before"]["end_ns"] < blocks["candidate"]["start_ns"]
        and blocks["candidate"]["end_ns"] < blocks["after"]["start_ns"],
        "nonadjacent bracket order",
    )
    for name in ("before", "after"):
        incumbent = blocks[name]["identity"]
        require(
            incumbent["firmware"] == KHH2
            and incumbent["identity"] == base["incumbent_files"]
            and incumbent["quiescence"]["pl0_ref_hz"] == base["host"]["pl0_ref_hz"],
            "incumbent identity drift",
        )
    candidate = blocks["candidate"]["identity"]
    require(
        all(candidate.get(k) == v for k, v in base["candidate"].items())
        and candidate["pl0_ref_hz"] == base["host"]["pl0_ref_hz"],
        "candidate identity drift",
    )
    scores = {b: [pair_rates(r) for r in blocks[b]["rounds"]] for b in BLOCKS}
    metrics = tuple(scores["before"][0])
    return {
        "phase_order": BLOCKS,
        "pairs_per_phase": 3,
        "paired_request_rates": scores,
        "median_rates": {b: {k: statistics.median(r[k] for r in scores[b]) for k in metrics} for b in BLOCKS},
        "median_relative_change": {
            a: {
                k: statistics.median(x[k] / y[k] - 1 for x, y in zip(scores["candidate"], scores[a], strict=True))
                for k in metrics
            }
            for a in ("before", "after")
        },
        "per_prompt_medians": {
            b: {
                prompt: {
                    k: statistics.median(r[prompt]["request"][k] for r in blocks[b]["rounds"])
                    for k in (*metrics, "ttft_s")
                }
                for prompt in PROMPTS
            }
            for b in BLOCKS
        },
        "isolated_read_lines_board_gain": None,
        "candidate_trace": "candidate-<round>-<prompt>.json holds raw per-position command cycles, retirements, PCs, fences, token IDs and bytes",
        "incumbent_drift": {
            k: statistics.median(x[k] / y[k] - 1 for x, y in zip(scores["after"], scores["before"], strict=True))
            for k in metrics
        },
    }


def main():
    # Python isolated mode explicitly loads only the verified local modules.
    import importlib.util
    import time

    spec = importlib.util.spec_from_file_location("gd4_trial", HERE / "trial.py")
    trial = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(trial)
    rt = trial.module("gd4_runtime", HERE / "runtime/runtime.py")
    phase, out = sys.argv[1], Path(sys.argv[2])
    if phase == "freeze":
        q = qualified(rt, trial, Path(sys.argv[3]))
        pins = {name: rt.digest(HERE / "khh2" / name) for name in INPUTS}
        require(pins == {n: s for n, (_, s) in INPUTS.items()}, "incumbent assets differ")
        require([len(trial.oracle(n)[1]["prompt_ids"]) for n in PROMPTS] == [6, 28], "incorrect prompt lengths")
        trial.write(
            out / "bracket-manifest.json",
            {
                "host": host_id(rt, trial),
                "qualification": q,
                "package_sha256": rt.digest(HERE / "SHA256SUMS"),
                "candidate": trial.identity(rt),
                "client_sha256": rt.digest(HERE / "control/affinity_client"),
                "model_sha256": rt.PROFILE["model_sha256"],
                "incumbent_files": pins,
                "prompts": {n: trial.oracle(n) for n in PROMPTS},
                "new_tokens": 16,
                "selection": "deterministic greedy; no RNG/seed",
                "profile": {
                    "khh2": "3 prefill and decode workers individually pinned to CPUs 0–2, polling zero",
                    "candidate": "host restricted to CPUs 0–2; numeric prefill and decode on PL",
                    "warmup": "one discarded BOS forward including logits before each request",
                },
                "order": BLOCKS,
                "rounds_per_phase": 3,
                "measure": "32 delivered tokens / sum of both prompt-to-final times; 30 later tokens / sum of post-first times",
            },
        )
        return
    if phase == "summary":
        trial.write(out / "bracket-results.json", summarize(trial, out))
        return
    require(phase in BLOCKS, "unknown bracket phase")
    base = trial.read(out / "bracket-manifest.json")
    identity = trial.live(rt) if phase == "candidate" else incumbent_live(rt, trial)
    start = time.monotonic_ns()
    rounds = []
    for i in range(3):
        row = {}
        for j, n in enumerate(PROMPTS):
            before = trial.host.wait_quiet()
            require(host_id(rt, trial) == base["host"], "host drift before request")
            obs = trial.run_child(
                "physical" if phase == "candidate" else "khh2",
                n,
                2 + 2 * (2 * i + j),
                out / f"{phase}-{i + 1}-{n}",
            )
            after = trial.host.quiet()
            require(host_id(rt, trial) == base["host"], "host drift after request")
            row[n] = {**obs, "before": before, "after": after}
        rounds.append(row)
    trial.write(
        out / (phase + ".json"),
        {
            "phase": phase,
            "identity": identity,
            "host": base["host"],
            "start_ns": start,
            "end_ns": time.monotonic_ns(),
            "rounds": rounds,
        },
    )


if __name__ == "__main__":
    main()
