"""Offline replay and fault injection for the matched board bracket."""

import argparse
import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace

import bracket
import package
import trial
from test_board import refuses


def replay(history):
    for round_id in range(1, 4):
        for name in bracket.PROMPTS:
            log = history / f"{round_id}-head-{name}"
            raw = log.with_suffix(".stderr").read_text()
            row = trial.read(log.with_suffix(".json"))
            expected = trial.oracle(name)[1]
            assert all(row[k] == v for k, v in expected.items())
            proof = bracket.audit_khh2(raw, row["output_ids"])
            assert len(proof["KHH_DECISION"]) == 17
    for orig, changed, reason in (
        ("weight_xor1=588fd2c3", "weight_xor1=0", "weight layout"),
        ("fallback=0", "fallback=1", "fallback"),
        ("flags_or3=0", "flags_or3=2", "per-port"),
        ("beats0=2785323", "beats0=2785322", "per-port"),
        ("KHH_DMA phase=decode", "missing phase=decode", "phase count"),
        ("KHH_DECISION phase=prefill", "missing phase=prefill", "token decisions"),
    ):
        assert orig in raw
        refuses(reason, lambda: bracket.audit_khh2(raw.replace(orig, changed), row["output_ids"]))
    print("PASS six archived KHH2 requests, token IDs, delivered bytes and four-port receipts")


def measurement(temp):
    # Synthetic times exercise denominators only.
    rows = {
        n: {"request": trial.rates({"ttft_s": ttft, "elapsed_s": elapsed})}
        for n, ttft, elapsed in (("short", 1, 2), ("storage", 2, 4))
    }
    scores = bracket.pair_rates(rows)
    assert scores == {"prompt_to_final_tok_s": 32 / 6, "post_first_decode_tok_s": 30 / 3}
    refuses("both prompts", lambda: bracket.pair_rates({"short": rows["short"]}))
    root = temp / "arithmetic"
    root.mkdir()
    host = {"boot": "arithmetic", "pl0_ref_hz": 1}
    candidate = {"exercise": "arithmetic"}
    trial.write(root / "bracket-manifest.json", {"host": host, "incumbent_files": {}, "candidate": candidate})
    for i, name in enumerate(bracket.BLOCKS):
        trial.write(
            root / (name + ".json"),
            {
                "host": host,
                "phase": name,
                "start_ns": 1 + 2 * i,
                "identity": (
                    {**candidate, "pl0_ref_hz": 1}
                    if name == "candidate"
                    else {"firmware": bracket.KHH2, "identity": {}, "quiescence": {"pl0_ref_hz": 1}}
                ),
                "end_ns": 2 + 2 * i,
                "rounds": [rows] * 3,
            },
        )
    out = bracket.summarize(trial, root)
    assert out["median_rates"]["before"] == scores and out["isolated_read_lines_board_gain"] is None
    assert out["median_relative_change"]["after"]["prompt_to_final_tok_s"] == 0
    p = root / "candidate.json"
    good = trial.read(p)
    for key, mutation, error in (
        ("host", {}, "drifting"),
        ("start_ns", 1, "order"),
        ("rounds", [], "drifting"),
        ("identity", {"exercise": "wrong"}, "candidate identity"),
    ):
        p.write_text(json.dumps({**good, key: mutation}))
        refuses(error, lambda: bracket.summarize(trial, root))
    print("PASS bracket arithmetic, incomplete phase, order and host drift")


def qualification_rejections(root):
    prior = root / "incomplete-qualification"
    prior.mkdir()
    host = SimpleNamespace(state=lambda: {"boot": "same"}, clock_rate=lambda: 1)
    observed = SimpleNamespace(read=trial.read, host=host, system_libraries=lambda _: {})
    runtime = SimpleNamespace(digest=lambda _: "current-suite")
    trial.write(prior / "results.json", {})
    manifest = {
        "board": {"boot": "wrong"},
        "system_libraries": {},
        "identity": {"pl0_ref_hz": 1},
        "suite_sha256": "superseded-suite",
    }
    p = prior / "manifest.json"
    p.write_text(json.dumps(manifest))
    refuses("qualification boot", lambda: bracket.qualified(runtime, observed, prior))
    manifest["board"]["boot"] = "same"
    p.write_text(json.dumps(manifest))
    refuses("same sealed package", lambda: bracket.qualified(runtime, observed, prior))


def lifecycle(temp):
    # Exercise actual incumbent load/restore shell with temporary ordinary files and command doubles.
    shell = (package.HERE / "bracket.sh").read_text()
    shell = shell.replace("/lib/firmware/xilinx/kv260-head4", "$SIM/installed")
    shell = shell.replace("/dev/kv260-hp-bench", "$SIM/test-node").replace("-c $incnode", "-e $incnode")
    shell = shell.replace("/sys/module/$driver", "$SIM/modules/$driver")
    start = shell.index("    /usr/bin/timeout ")
    end = shell.index(" 8>&-", start)
    shell = shell[:start] + "    workload" + shell[end:]
    setup = r"""
set -euo pipefail
export SIM=$1
mode=$2; bundle=$SIM/bundle; out=$SIM; starter=k26-starter-kits; current=$starter
exec 8>>"$SIM/events"
image_is() { [[ $1 == "$current" ]]; }
await_image() { image_is "$1"; }
firmware() { echo "${current:+$current.bit.bin}"; }
xmutil() {
    echo "$*" >&8
    case $1 in unloadapp) current=;; loadapp) current=$2;; *) return 99;; esac
}
modinfo() { case $2 in name) echo khh2;; vermagic) echo "$(uname -r) fixture";; esac; }
stat() { case $3 in "$SIM/test-node") echo 0:600;; "$SIM/installed") echo 0:755;; *) echo 0:644;; esac; }
find() { printf xxx; }
readlink() { echo "$SIM/modules/khh2"; }
insmod() { echo insmod >&8; mkdir -p "$SIM/modules/khh2"; echo 0 > "$SIM/modules/khh2/refcnt"; touch "$SIM/test-node"; }
rmmod() { echo rmmod >&8; rm "$SIM/modules/khh2/refcnt" "$SIM/test-node"; rmdir "$SIM/modules/khh2"; }
setfacl() { echo "acl $1" >&8; }
workload() {
    echo workload >> "$SIM/events"
    case $mode in fail) return 55;; busy) touch "$SIM/busy";; esac
}
"""
    for mode, rc in (("normal", 0), ("fail", 55), ("busy", 72)):
        root = temp / mode
        src = root / "bundle/khh2/firmware"
        src.mkdir(parents=True)
        (root / "installed").mkdir()
        for n in ("kv260-head4.bit.bin", "kv260-head4.dtbo", "shell.json"):
            (src / n).touch()
            (root / "installed" / n).touch()
        helper = src.parent / "khb_quiescent"
        helper.write_text('#!/bin/sh\necho quiet >> "$SIM/quiets"\ntest ! -f "$SIM/busy"\n')
        helper.chmod(0o755)
        proc = subprocess.run(
            ["bash", "-c", setup + shell + "\nrun_incumbent before", "fixture", str(root), mode],
            text=True,
            capture_output=True,
        )
        events = (root / "events").read_text().splitlines()
        assert proc.returncode == rc, (mode, proc.returncode, proc.stderr, events)
        assert events[:6] == ["unloadapp 0", "loadapp kv260-head4", "insmod", "acl -m", "workload", "acl -b"], (
            events
        )
        assert (root / "quiets").read_text().splitlines() == ["quiet", "quiet"]
        assert (root / "test-node").exists() == (mode == "busy")
        if mode == "busy":
            assert len(events) == 6
        else:
            assert events[6:] == [
                "rmmod",
                "unloadapp 0",
                "loadapp k26-starter-kits",
                f"restored k26-starter-kits after before; workload_rc={rc}",
            ], events
    print("PASS incumbent load, grant, revoke, restore, workload failure and uncertain-DMA retention")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for arg in ("historical", "oracles", "fixture-product"):
        ap.add_argument("--" + arg, type=Path, required=True)
    a = ap.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "oracles").mkdir()
        for n, sha in package.ORACLES.items():
            package.copy(a.oracles / n, root / "oracles" / n, sha)
        trial.HERE = root
        replay(a.historical)
        measurement(root)
        qualification_rejections(root)
        lifecycle(root)
        refuses("fixture refused", lambda: package.admit(a.fixture_product))
    print("PASS offline only; board programming, candidate timing and promotion unmeasured")


if __name__ == "__main__":
    main()
