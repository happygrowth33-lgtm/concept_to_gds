"""Rescore the public R19 matrix from captured bus events and the frozen request."""
import argparse
import csv
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIXTURE = HERE.parent / "resident-ffn4-rope/replay"
M4 = HERE.parent / "resident-ffn4-rope-m4/system"
LOCAL = {1, 2, 3, 4, 5, 7, 8, 9, 10, 11, 12}
CASES = ("m4-1-1", "readline-1-1", "m4-24-12", "readline-24-12")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def load_deck():
    rows = [tuple(map(int, line.split())) for line in (FIXTURE / "expected.tsv").read_text().splitlines()]
    return dict((row[:2], row) for row in rows)


def public_score(folder, deck, request):
    from verify_public import visible_receipt
    from validate import audit_trace

    raw = (folder / "full.csv").read_bytes()
    receipt = json.loads((folder / "score.json").read_text())
    revision = (folder / "system-revision").read_text().strip()
    source = "29b79f25c8cfccabf56875ad9622e35e278cac34" if folder.name.startswith("m4-") else "692b0fa99a6774530a119c5d3be207e87f4090b2"
    require(revision == source, "simulator source revision")
    require(sha(folder / "full.csv") == receipt["hashes"]["full.csv"], "trace digest")
    require((folder / "full.code").read_text().strip() == "0" and (folder / "full.err").stat().st_size == 0, "simulator exit")
    require(receipt["result"] == "PASS" and receipt["native_a53"]["cases"] == 121, "private numeric audit")
    reference = json.loads((M4 / "receipt.json").read_text())["runs"]["m4"]["sha256"]
    require(all(receipt["hashes"][k] == reference[k] for k in ("ffn-in.bin", "ffn-out.bin")), "raw FFN witness digest")
    scored = visible_receipt(raw, request, deck)
    captured, _, _ = audit_trace(raw, deck, None, None)
    audited = receipt["frozen_replay_audit"]
    for field in ("ffn_cycles", "scorer_input_sha256", "row_counts", "retired_token_ids", "published_token_ids"):
        require(captured[field] == audited[field], "FFN streams or published events " + field)
    measured = audited["frozen_score"]
    require(all(scored[k] == measured[k] for k in scored), "frozen versus public scoring")
    rows = {}
    phases = {}
    for row in csv.reader(raw.decode("ascii").splitlines()):
        if row[0] != "retire":
            continue
        pos, index, op, lr, lw, rd, wr, ar, b, cycles = map(int, row[1:])
        key = pos, index
        require(key not in rows, "duplicate retirement")
        rows[key] = (op, lr, lw, rd, wr, ar, b, cycles)
        groups = ["all"]
        if op in LOCAL:
            groups.append("local")
        section = "decode6" if pos == 6 else "prefill0_5"
        for group in groups:
            totals = phases.setdefault(section + ":" + group, Counter())
            totals.update(commands=1, cycles=cycles, logical_reads=lr, physical_reads=rd, writes=wr, ar=ar, b=b)
    for key, totals in phases.items():
        require(dict(totals) == receipt["phase_command_sums"][key], "phase totals " + key)
    # The testbench polls status every 1,026 edges. Account for the two
    # fetch/issue edges per interval; positions five and six also read a token.
    spans = []
    for pos in range(7):
        work = [v[-1] for (p, pc), v in rows.items() if p == pos and pc != 0]
        edges = sum(work) + 2 * (len(work) - 1) + 3
        polls = (edges + 1025) // 1026
        spans.append(8 + polls * 1026 + 2 * (5 + int(pos >= 5)))
    require(sum(spans) + 1072 == scored["cycles"], "MMIO boundaries disagree with final raw clock")
    require(spans == receipt["mmio_interval_reconstruction"]["token_call_clocks_by_position"], "published token intervals")
    return rows, dict(
        whole_request_clocks=scored["cycles"],
        six_position_prefill_call_clocks=sum(spans[:6]),
        first_token_through_next_token_call_clocks=spans[6],
        decode=phases["decode6:all"],
        decode_local=phases["decode6:local"],
        prefill=phases["prefill0_5:all"],
        prefill_local=phases["prefill0_5:local"],
    )


def score_matrix():
    # The existing public checker enforces full order, per-port accounting,
    # output tokens, watcher count, engine totals and tokenizer bytes.
    sys.path.insert(0, str(FIXTURE.parent / "stalled"))
    from validate import FIXTURE as fixture_pin
    require(sha(FIXTURE / "fixture.json") == fixture_pin, "sealed workload metadata")
    fixture_manifest = json.loads((FIXTURE / "fixture.json").read_text())
    for name in ("request.json", "expected.tsv"):
        require(sha(FIXTURE / name) == fixture_manifest["fixture_files_sha256"][name], "input digest " + name)
    request = json.loads((FIXTURE / "request.json").read_text())
    deck = load_deck()
    rows, results = {}, {}
    for name in CASES:
        folder = HERE / "matrix" / name
        rows[name], results[name] = public_score(folder, deck, request)
    require(sha(HERE / "matrix/m4-1-1/full.csv") == sha(M4 / "raw/full.csv"), "nominal M4 did not reproduce R18")
    for profile in ("1-1", "24-12"):
        base, candidate = rows["m4-" + profile], rows["readline-" + profile]
        require(list(base) == list(candidate), "candidate command order")
        for key, a in base.items():
            b = candidate[key]
            require(a[:3] == b[:3] and a[4] == b[4] and a[6] == b[6], "logical or write traffic " + str(key))
            if a[0] not in LOCAL:
                require(a[3:7] == b[3:7], "nonlocal traffic " + str(key))
    for design in ("m4", "readline"):
        for key, nominal in rows[design + "-1-1"].items():
            require(nominal[:-1] == rows[design + "-24-12"][key][:-1], "traffic changed with latency")
    local_cost = {}
    for design in ("m4", "readline"):
        by_position = [Counter() for _ in range(7)]
        for (pos, pc), nominal in rows[design + "-1-1"].items():
            op, _, _, _, _, ar, b, cycles = nominal
            if op not in LOCAL:
                continue
            delay = rows[design + "-24-12"][pos, pc][-1] - cycles
            transfer_sum = 23 * ar + 11 * b
            totals = by_position[pos]
            totals.update(commands=1, observed_added_command_clocks=delay,
                          added_response_edges_from_transactions=transfer_sum,
                          response_edges_outside_observed_command_delta=transfer_sum - delay)
            if delay != transfer_sum:
                totals.update({f"op{op}_difference_clocks": transfer_sum - delay})
        local_cost[design] = by_position
    results["local_latency_sensitivity_by_position"] = local_cost
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    result = json.dumps(score_matrix(), indent=2, sort_keys=True) + "\n"
    if args.check:
        require(result == (HERE / "matrix.json").read_text(), "matrix.json differs from public replay")
        print("PASS all four R19 traces and summary rows")
    else:
        print(result, end="")
