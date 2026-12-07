"""Replay raw phase records and bind each certified token to the model output."""
import argparse
import collections
import json
from pathlib import Path

COUNTS = {"warmup": 1, "prefill": 1, "decode": 15}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def parse(raw):
    streams = collections.defaultdict(list)
    for line in raw.splitlines():
        tag, _, rest = line.partition(" ")
        if tag not in ("KHH_DECISION", "KHH_HOOK", "KHH_DMA", "PFL_APPLY",
                       "PFL_NATIVE", "PFL_LAUNCH", "PFL_FAIL"):
            continue
        pairs = [word.split("=", 1) for word in rest.split()]
        record = {key: int(v) if v.lstrip("-").isdecimal() else v for key, v in pairs}
        require(len(record) == len(pairs), f"duplicate key in {tag}")
        streams[tag].append(record)
    return streams


def phase_groups(records):
    groups = collections.defaultdict(list)
    for record in records:
        groups[record["phase"]].append(record)
    return groups


def audit(record, raw, combo):
    streams = parse(raw)
    hook = phase_groups(streams["KHH_HOOK"])
    dma = phase_groups(streams["KHH_DMA"])
    decisions = phase_groups(streams["KHH_DECISION"])
    require(set(hook) == set(dma) == COUNTS.keys(), "unexpected phase")
    require(set(decisions) <= COUNTS.keys(), "unexpected decision phase")
    require(len(record["output_ids"]) == 16, "expected 16 output IDs")
    verified = []
    fallback = []
    for phase, count in COUNTS.items():
        require(len(hook[phase]) == len(dma[phase]) == 1, f"duplicate phase {phase}")
        h, d = hook[phase][0], dma[phase][0]
        if combo:
            require(h == record["head_decision"][phase], "raw/JSON hook mismatch")
            require(d == record["head_dma"][phase], "raw/JSON DMA mismatch")
        require(h["calls"] == d["calls"] == count, f"hook/DMA calls {phase}")
        require(0 <= h["certified"] <= count and h["errors"] == 0
                and h["fallback"] == count - h["certified"], f"decisions {phase}")
        require(d["rows"] == count*262144 and d["bytes"] == count*178259296
                and d["cycles"] > 0, f"DMA accounting {phase}")
        dec = decisions[phase]
        require(sum(e["token"] >= 0 for e in dec) == h["certified"], "certified traces")
        # Runs with flagged DMA can return before logging individual KHH_DECISION.
        require(len(dec) <= count, "too many decision records")
        expected = {"warmup": None, "prefill": record["output_ids"][:1],
                    "decode": record["output_ids"][1:]}[phase]
        for index, event in enumerate(dec):
            token = event["token"]
            if token == -1:
                continue
            require(0 <= token < 262144 and token == event["first"]
                    and 0 <= event["second"] < 262144 and event["second"] != token
                    and event["radius_q40"] >= 0
                    and event["lead_q40"] - event["runner_q40"] > 2*event["radius_q40"],
                    f"invalid winner certificate {phase} {index}")
            if expected is not None and len(dec) == count:
                require(token == expected[index], f"winner/output mismatch {phase} {index}")
        verified.append(h["certified"])
        fallback.append(h["fallback"])
    require(not streams["PFL_FAIL"], "prefill transport failed")
    if combo:
        for tag, key in (("PFL_LAUNCH", "pfl_launch"), ("PFL_NATIVE", "pfl_native"), ("PFL_APPLY", "pfl_apply")):
            require(streams[tag] == record[key], f"raw/JSON {tag}")
        events = streams["PFL_APPLY"]
        if record["arm"] == "prefill":
            require(len(events) == 2 and [e["same_pair"] for e in events] == [0, 1]
                    and all(e["positions"] == len(record["prompt_ids"]) for e in events),
                    "mismatched gate/up application")
    return {"prompt": record["prompt"], "arm": record["arm"], "round": record["round"],
            "verified": record.get("verified", False), "positions": len(record["prompt_ids"]),
            "commands": len(streams["PFL_LAUNCH"]), "head_certified": verified, "head_fallback": fallback}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--legacy", action="store_true")
    args = parser.parse_args()
    out = []
    for rec in map(json.loads, (args.directory / "runs.jsonl").read_text().splitlines()):
        if args.legacy:
            if rec["arm"] != "pl":
                continue
            name = "{round}-pl-{prompt}".format(**rec)
        else:
            name = "{round}-{prompt}-{arm}".format(**rec) + ("-qualify" if rec["verified"] else "")
        out.append(audit(rec, (args.directory / (name+".stderr")).read_text(), not args.legacy))
    require(bool(out), "no matching runs")
    print(json.dumps(out, indent=2))

if __name__ == "__main__":
    main()
