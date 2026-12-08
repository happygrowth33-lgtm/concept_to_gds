"""Rebuild public measurements from a private, already collected terminal run."""
import argparse
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def records(text, tag):
    return [dict(field.split("=", 1) for field in line.split()[1:])
            for line in text.splitlines() if line.startswith(tag + " ")]


def extract(source):
    root = source / "result"
    model = root / "model"
    v = read(source / "verification.json")
    assert sha(source / "verification.json") == "7f7557e413799219fbd468f5bac0f381f85e27ca50d145294b46718653c90c6e"
    assert v["verified"] and v["qualified_pair"] is None
    inventory = read(root / "COLLECTION.json")["files"]
    assert set(inventory) == {p.relative_to(root).as_posix() for p in root.rglob("*")
                              if p.is_file() and p.name != "COLLECTION.json"}
    for name, info in inventory.items():
        path = root / name
        assert path.is_relative_to(root) and path.stat().st_size == info["bytes"] and sha(path) == info["sha256"]
    assert len(inventory) == v["original_result_files_rehashed"] == 155
    term = read(source / "terminal.json")
    assert sha(source / "terminal.json") == v["terminal_evidence_sha256"]
    assert sha(root / "COLLECTION.json") == v["original_collection_sha256"]
    assert term["boot"] == term["unit_state"]["boot"] and term["invocation"] and term["attested_by_invocation_journal"]
    assert term["workload_exit"] == term["restored_exit"] == 0 and term["restoration_confirmed"]
    man = read(model / "manifest.json")
    summary = read(model / "summary.json")
    del summary["prior_rejection"]["evidence"]  # Original legacy run directory.
    measured = []
    for line, name in zip((model / "runs.jsonl").read_text().splitlines(), man["plan"], strict=True):
        row = json.loads(line)
        data, log = model / (name + ".json"), model / (name + ".stderr")
        assert sha(data) == row["stdout_sha256"] and sha(log) == row["stderr_sha256"]
        actual = read(data)
        assert all(actual[k] == row[k] for k in actual)
        text = log.read_text()
        pool, = records(text, "GEMMA_POOL")
        worker = records(text, "GEMMA_POOL_WORKER")
        assert len({w["tid"] for w in worker}) == 3
        hooks = [{k: (h[k] if k == "phase" else int(h[k])) for k in ("phase", "calls", "certified", "fallback", "errors")}
                 for h in records(text, "KHH_HOOK")]
        dma = records(text, "PFL_RETURN")
        assert all(r["transport"] == "dma" for r in dma)
        pre = row["host_before"]
        measured.append(dict(label=name, **{k: row[k] for k in (
            "arm", "prompt", "qualify", "round", "status", "converter", "qkv_layers", "threads", "eog",
            "prompt_ids", "output_ids", "delivered_hex", "prefill_s", "ttft_s", "elapsed_s", "counts",
            "stderr_sha256", "stdout_sha256")},
            cpu_sample={k: pre[k] for k in ("interval_s", "busy_fraction", "busy_cores_0_2", "quiet")},
            pool=dict(mode=pool["mode"], members=int(pool["members"]), checked=int(pool["checked"]),
                      poll=int(pool["poll"]), cpus=sorted(int(w["cpus"]) for w in worker)),
            head_hooks=hooks, dma_returns={k: sum(int(r[k]) for r in dma) for k in
                                           ("write_bytes", "b_responses", "write_fault", "pio_words")}))
    temps = {k: [int(t.split()[-1]) for t in vals] for k, vals in v["thermal_before_after"].items()}
    sources = {p.name: sha(p) for p in [source / "verification.json", source / "terminal.json",
               root / "COLLECTION.json", model / "manifest.json", model / "summary.json", model / "runs.jsonl"]}
    input_hashes = {Path(k).name: h for k, h in man["inputs"].items()}
    assert len(input_hashes) == len(man["inputs"])
    facts = dict(cohort=v["cohort"], qualified_pair=v["qualified_pair"], gold=v["golden"],
                 environment=v["environment"], endpoint_temperatures_millideg_C=temps,
                 device_endpoints={k: {f: d[f] for f in ("pl0_ref_hz", "status", "pending", "quiescent")}
                                   for k, d in v["quiescence"].items()},
                 attested_by_invocation_journal=term["attested_by_invocation_journal"],
                 workload_exit=term["workload_exit"], restoration_exit=term["restored_exit"],
                 starter_image_restored=term["restoration_confirmed"],
                 source_sha256=sources, verified_inventory_files=len(inventory),
                 runtime_revision=man["source"], trial_sha256=man["program_sha256"],
                 runtime_input_sha256=input_hashes, oracle_sha256=man["oracles"],
                 request_schedule=man["plan"])
    return {"physical.json": facts, "summary.json": summary, "requests.jsonl": measured}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("collection", type=Path)
    parser.add_argument("--output", type=Path, help="fresh directory for public projections")
    opts = parser.parse_args()
    if opts.output:
        opts.output.mkdir()
    for name, data in extract(opts.collection.resolve()).items():
        if name.endswith(".jsonl"):
            text = "".join(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n" for row in data)
        else:
            text = json.dumps(data, indent=2, sort_keys=True) + "\n"
        if opts.output:
            (opts.output / name).write_text(text)
        else:
            assert (HERE / name).read_text() == text, name
    print("PASS 155 archived file hashes, closure and public projections")
