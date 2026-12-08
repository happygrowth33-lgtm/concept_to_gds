#!/usr/bin/env python3
"""Check every retire, HP byte count, DDR result and feedback edge of the 16-output request."""
import argparse
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path

from ffn_system_fixture import HOLDOUT_NATIVE, ollama_request, sha
from ddr_score import LOCAL, check_local_decode, check_stats


def check(value, message):
    if not value:
        raise ValueError(message)


def score(fixture, run, trace, native_path, ollama_path):
    pinned = json.loads((fixture/"fixture.json").read_text())
    request = json.loads((fixture/"request.json").read_text())
    for name, digest in pinned["fixture_files_sha256"].items():
        check(sha(fixture/name) == digest, f"changed fixture file {name}")
    native = json.loads(native_path.read_text())
    ollama = ollama_request(ollama_path, request["prompt"])["response"]
    if request["prompt"] == "holdout":
        check(sha(native_path) == HOLDOUT_NATIVE, "changed independent native holdout")
    check(sha(native_path) == request["native_source_sha256"] == pinned["native_source_sha256"]
          and sha(ollama_path) == request["ollama_source_sha256"] == pinned["ollama_source_sha256"],
          "changed independent reference")
    prompt, expected = native["prompt_ids"], native["output_ids"]
    check(expected == request["expected_ids"] and len(expected) == 16 and prompt == request["prompt_ids"]
          and ollama["context"] == prompt[1:]+expected, "native/Ollama IDs differ")
    gate = json.loads((run/"source-gate.json").read_text())
    check(gate["native_ffn"] == "shared-head-four-ports" and gate["ffn_weight_arena_bytes"] == 0
          and gate["rom_sha256"] == pinned["rom_sha256"] == sha(fixture/"deck.hex"), "wrong FFN/ROM")
    plan = {}
    for line in (fixture/"expected.tsv").read_text().splitlines():
        pos, idx, *descriptor = map(int, line.split())
        plan[pos, idx] = descriptor
    watches = Counter(int(line.split()[0]) for line in (fixture/"watched.tsv").read_text().splitlines())
    submit, tokens, ddr, ffn, summary, engines = [], [], [], [], [], {}
    totals = defaultdict(lambda: [0]*5)
    ports = {}
    hp_totals = [[0]*4 for _ in range(4)]
    target_positions = len(prompt)+len(expected)-1
    warm, last = request["warmup_last"], request["gather_last"]
    order = [(0, 0)] + [(p, i) for p in range(target_positions)
                         for i in range(1, (warm if p<len(prompt)-1 else last)+1)]
    commands = {}
    retires = 0
    for line_no, row in enumerate(csv.reader(trace), 1):
        check(bool(row), f"empty event at {line_no}")
        kind, fields = row[0], list(map(int, row[1:]))
        if kind == "submit":
            p, tok, gather = fields
            check(p == len(submit) and p < target_positions, f"duplicate/out-of-order submit at {p}")
            if p < len(prompt):
                check(tok == prompt[p], f"wrong prompt input {p}")
            else:
                step = p-len(prompt)
                check(len(tokens) == step+1 and tok == tokens[step],
                      f"decode feedback mismatch at position {p}: got {tok}, prior hardware result {tokens[-1:]}")
            check(gather == int(p+1 >= len(prompt)), f"wrong gather flag at {p}")
            submit.append(tok)
        elif kind == "port":
            p, i, lane, *traffic = fields
            check(0 <= lane < 4 and len(traffic) == 4 and (p,i,lane) not in ports, "bad HP event")
            check(retires < len(order) and order[retires] == (p, i), "HP event has no current command")
            ports[p,i,lane] = traffic
            for metric, value in enumerate(traffic):
                hp_totals[lane][metric] += value
        elif kind == "retire":
            p, i, op, rd, wr, *counts, cycles = fields
            check(retires < len(order) and order[retires] == (p,i) and (i == 0 or len(submit) == p+1),
                  f"missing or misordered retirement {p},{i}")
            desc = plan[p,i]
            check(op == desc[0] and (rd,wr) == tuple(desc[9:11]) and cycles > 0, f"retire disagrees with deck {p},{i}")
            traffic = [ports.pop((p,i,lane), [0]*4) for lane in range(4)]
            check(counts == list(map(sum, zip(*traffic))) and counts[1] == wr
                  and (op in LOCAL or (counts[0]>=rd and bool(rd)==bool(counts[0]))), f"physical AXI accounting mismatch {p},{i}")
            commands[p,i] = (op,rd,wr,*counts,cycles)
            totals[op] = [x+y for x,y in zip(totals[op], [1]+counts)]
            retires += 1
        elif kind == "ffn":
            p, i, layer, cycles, *ledger = fields
            check(retires and order[retires-1] == (p,i) and plan[p,i][:2] == [17,layer] and cycles>0,
                  f"FFN event without corresponding retirement {p},{i}")
            check(ledger == [1392640//4]*12+[688,0,0,0]+[0]*4, f"four-port FFN striping failed {p},{layer}")
            ffn.append((p,layer))
        elif kind == "ddr_token":
            p, token = fields
            step = len(ddr)
            check(step < len(expected) and p == len(prompt)-1+step and order[retires-1] == (p,last),
                  f"unexpected DDR result at {p}")
            check(token == expected[step], f"DDR token mismatch at output {step}: got {token}, expected {expected[step]}")
            ddr.append(token)
        elif kind == "token":
            step, tok = fields
            check(step == len(tokens) and len(ddr) == step+1, f"MMIO token without DDR result at {step}")
            check(tok == ddr[step] == expected[step], f"MMIO token mismatch at output {step}: got {tok}, expected {expected[step]}")
            tokens.append(tok)
        elif kind == "summary":
            summary.append(fields)
        elif kind == "engine":
            op, *metrics = fields
            check(op not in engines, "duplicate engine")
            engines[op] = metrics
        else:
            raise ValueError(f"unknown event {kind}")
    check(len(tokens) == len(expected) and len(submit) == target_positions, "incomplete autoregressive sequence")
    check(retires == len(order) and not ports and len(summary) == 1 and summary[0][:2] ==
          [retires,sum(watches[t] for t in submit)] and summary[0][2]>0, "retirement/watch summary mismatch")
    check(engines == dict(totals), "engine summary mismatch")
    check(ffn == [(p,l) for p in range(target_positions) for l in range(18)], "FFN coverage mismatch")
    delivered = "".join(request["pieces_hex"][str(t)] for t in tokens)
    check(delivered == request["expected_prefix_hex"] == native["delivered_hex"] == ollama["response"].encode().hex(),
          "delivered byte stream differs")
    check((run/"full.code").read_text().strip() == "0" and (run/"full.err").stat().st_size == 0, "incomplete simulation")
    for file, extent in (("ffn-in.bin",688), ("ffn-out.bin",2560)):
        check((run/file).stat().st_size == len(ffn)*extent, f"short FFN dump {file}")
    # Every demand, including reads served from the line buffer, uses the descriptor
    # byte budget. Physical fill traffic is independently reconciled with HP handshakes.
    timing, logical = check_stats(run, 24, 12, commands)
    decode_sample = check_local_decode(run, logical)
    with (run/"position-timing.csv").open() as source:
        spans = [list(map(int, row)) for row in list(csv.reader(source))[1:]]
    check(len(spans) == len(submit), "Missing MMIO interval")
    starts, ends = [], []
    for p, input_id, gather, start, end, result in spans:
        check(p == len(starts) and input_id == submit[p] and gather == int(p>=len(prompt)-1)
              and result == (tokens[p-len(prompt)+1] if gather else 0), "Position timing token mismatch")
        check(end > start and (not ends or start == ends[-1]), "Noncontiguous MMIO interval")
        starts.append(start)
        ends.append(end)
    check(ends[-1] == summary[0][2], "MMIO interval differs from final cycle")
    k = len(prompt)-1
    interval = dict(startup_cycles=starts[0], prompt_to_first_output_cycles=ends[k]-starts[0],
                    post_first_to_final_cycles=ends[-1]-ends[k], prompt_to_final_cycles=ends[-1]-starts[0],
                    token_call_cycles=[end-start for start,end in zip(starts,ends)])
    totals_all = [row for key,row in timing.items() if key.split(":")[1]=="all"]
    least_read = min(row['first_min'] for row in totals_all if row['ar'])
    least_write = min(row['b_min'] for row in totals_all if row['b'])
    check((least_read,least_write) == (24,12), "Observed AXI latency minimum differs from 24/12")
    logical_counts = dict(commands=len(logical), demand_read_beats=sum(r["demand_read_beats"] for r in logical.values()),
                          physical_read_beats=sum(r["physical_read_beats"] for r in logical.values()),
                          demand_write_beats=sum(r["demand_write_beats"] for r in logical.values()))
    return dict(axi_latency_minimum_cycles=dict(first_read=least_read,write_response=least_write),
                mmio_intervals=interval, local_traffic=logical_counts, position_6_address_trace=dict(decode_sample),
                rtl_revision=(run/"system-revision").read_text().strip(), prompt=request["prompt"],
                model_sha256=pinned["model_sha256"], rom_sha256=pinned["rom_sha256"], input_positions=len(submit),
                feedback_edges=len(tokens)-1, mmio_ids=tokens, ddr_ids=ddr, delivered_hex=delivered,
                text=bytes.fromhex(delivered).decode(), retirements=retires, watched_results=summary[0][1],
                ffn_commands=len(ffn), request_cycles=summary[0][2], hp_read_write_ar_b=hp_totals,
                native_sha256=sha(native_path), ollama_sha256=sha(ollama_path),
                ffn_input_sha256=sha(run/"ffn-in.bin"), ffn_output_sha256=sha(run/"ffn-out.bin"),
                logit_comparison="Winning token only; no per-logit oracle")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("fixture","run","native","ollama"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--trace", type=Path, help="use a separate trace for mutation checks")
    parser.add_argument("--mutation-controls", action="store_true",
                        help="require rejection of an illegal MMIO ID and a wrong feedback token")
    args = parser.parse_args()
    trace = args.trace or args.run/"full.csv"
    with trace.open() as f:
        report = score(args.fixture, args.run, f, args.native, args.ollama)
    if args.mutation_controls:
        original = trace.read_text().splitlines(keepends=True)
        first_decode = len(json.loads((args.fixture/"request.json").read_text())["prompt_ids"])
        mutations = [(f"token,0,", "token,0,262144\n", "MMIO token mismatch at output 0"),
                     (f"submit,{first_decode},", f"submit,{first_decode},2,1\n", "decode feedback mismatch")]
        rejected = []
        for prefix, replacement, diagnostic in mutations:
            changed = [replacement if row.startswith(prefix) else row for row in original]
            check(sum(row.startswith(prefix) for row in original) == 1, "missing mutation target")
            try:
                score(args.fixture, args.run, iter(changed), args.native, args.ollama)
            except ValueError as error:
                check(str(error).startswith(diagnostic), "unexpected reason for rejecting mutation")
                rejected.append({"injected": replacement.strip(), "rejection": str(error)})
            else:
                raise ValueError(f"accepted mutated event {replacement.strip()}")
        report["rejected_mutations"] = rejected
    report["trace_sha256"] = sha(trace)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
