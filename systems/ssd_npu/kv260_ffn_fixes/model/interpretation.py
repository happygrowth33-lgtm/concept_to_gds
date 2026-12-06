"""Print the application interpretation from the frozen board trace and independent FFN replays."""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import median

TRACE_SHA = "13af5e76f28b21d4e3150316af8aaf512695aa9ca7b479cd322a0909cf5f6564"
RTL_SHA = "2128305d449c8fb36ceb709ac9241c96e42b61dcbcaaf238bc523713cc0d3e3d"


def read_rows(path):
    if hashlib.sha256(path.read_bytes()).hexdigest() != TRACE_SHA:
        raise ValueError("Expected the frozen KHH1 213⅓ MHz per-request trace")
    rows = [r for r in map(json.loads, path.read_text().splitlines()) if
            r["arm"] == "pl" and r["round"] in (1, 2, 3) and r["prompt"] in ("short", "storage")]
    for k in (1, 2, 3):
        group = [r for r in rows if r["round"] == k]
        assert sorted(len(r["prompt_ids"]) for r in group) == [6, 28]
        assert all(len(r["output_ids"]) == 16 and r["oracle_pass"] for r in group)
    return rows


def select(path, lanes, batch, stalled):
    data = json.loads(path.read_text())
    if "candidate_rtl_sha256" in data and data["candidate_rtl_sha256"]["prefill_ws_proj.v"] != RTL_SHA:
        raise ValueError("RTL revision differs from the released prefill kernel")
    [row] = [r for r in data["batches"] if (r["token_lanes"], r["batch"], r["seeded_stalls"])
             == (lanes, batch, stalled)]
    assert row["act_beats"] == batch*43 and row["outputs"] == 4096*batch
    return row


def report(args):
    rows = read_rows(args.trace)
    groups = [[r for r in rows if r["round"] == k] for k in (1, 2, 3)]
    seconds = [sum(r["elapsed_s"] for r in g) for g in groups]
    totals = [32/t for t in seconds]
    mid = seconds.index(median(seconds))
    prefill = sum(r["prefill_s"] for r in groups[mid])
    head = sum(r["dma"]["prefill"]["ioctl_ns"] for r in groups[mid])/1e9
    margins = [1000*t*(1 - 1/1.03) for t in seconds]
    print("# Gemma full-request break-even for layer-0 gate/up\n")
    print(f"The physical KHH1 baseline delivered **{median(totals):.3f} output token/s**. "
          f"Its median round spent {seconds[mid]*1000:,.3f} ms from prompt to last byte across "
          f"two requests (6 and 28 input positions, 16 output tokens each). "
          f"Prefill accounted for {prefill*1000:.3f} ms, including {head*1000:.3f} ms of output-head "
          f"ioctl calls. The remaining {(seconds[mid]-prefill)*1000:,.3f} ms occurred outside prefill. "
          "The board trace reports no separate time for the replaced CPU gate/up phase.\n")
    print("The table covers one layer's 4,096 gate/up rows on one 128-bit input stream. "
          "Each time uses a hypothetical 125 or 200 MHz kernel clock and the no-source-stall cycles. "
          "The rates count prompt positions completing this operator.\n")
    print("| Schedule, token lanes | Cycles (ideal / seeded) | Weight MB / group | "
          "ms/position (125 / 200 MHz) | Positions/s (125 / 200 MHz) |")
    print("|---|---:|---:|---:|---:|")
    for label, path, lanes, batch in [("8 scalar calls, 1", args.scalar, 1, 8),
                                      ("B1 stationary, 1", args.b1, 1, 1),
                                      ("B8 stationary, 1", args.b8, 1, 8),
                                      ("B8 stationary, 4", args.b8, 4, 8),
                                      ("B8 stationary, 8", args.b8, 8, 8)]:
        ideal = select(path, lanes, batch, False)
        seeded = select(path, lanes, batch, True)
        cycles = ideal["cycles"]
        ms = [cycles / (batch * mhz * 1000) for mhz in (125, 200)]
        print(f"| {label} | {cycles:,} / {seeded['cycles']:,} | "
              f"{ideal['weight_beats']*16/1e6:.5f} | {ms[0]:.4f} / {ms[1]:.4f} | "
              f"{1000/ms[0]:,.0f} / {1000/ms[1]:,.0f} |")
    # Descriptor count uses the actual prompt lengths in one rated round.
    # B4 and B6 are independent input-shape replays on the same storage-prefix fixture.
    group_sizes = [6, 8, 8, 8, 4]
    inputs = {4: args.b4, 6: args.b6, 8: args.b8}
    shape_rows = [select(inputs[b], 4, b, False) for b in group_sizes]
    cycles = sum(r["cycles"] for r in shape_rows)
    stream_bytes = sum((r["weight_beats"]+r["act_beats"])*16 for r in shape_rows)
    result_bytes = sum(8*r["outputs"] for r in shape_rows)
    print(f"\nFor the actual prompt lengths, a layer-0-only schedule needs five commands "
          f"(6 positions, then 8+8+8+4). Using the measured four-lane cycles for each shape gives "
          f"**{cycles:,} cycles**, or {cycles/125_000:.3f} / {cycles/200_000:.3f} ms per "
          "two-request round at 125 / 200 MHz. This counterfactual assumes serial commands, "
          "continuous input and ready output. The B4/B6/B8 replays used storage-prompt activations. "
          "Exact model output after replacing the CPU floating-point operator remains unverified.\n")
    print(f"The five commands consume {stream_bytes:,} input bytes. "
          f"At 200 MHz, a 128-bit port peaks at 3.2 GB/s. If aggregate payload bandwidth drops to "
          f"80% of wire rate, the input-only floor is {stream_bytes/2.56e6:.3f} ms. "
          f"Writing all {result_bytes:,} Q40 result bytes over the same aggregate bandwidth would raise "
          f"the transfer floor to {(stream_bytes+result_bytes)/2.56e6:.3f} ms. "
          "Use the larger of the cycle and transfer times when the two overlap. "
          "Integrated conversion, launches, contention and exposed writeback add time.\n")
    print("For round i, let D be the elapsed CPU time actually removed from its critical path, "
          "C the complete installed replacement time, and Tᵢ the recorded round duration, all in seconds. "
          "The E2E rate is the median of 32/(Tᵢ − Dᵢ + Cᵢ). Any net gain requires Dᵢ > Cᵢ "
          "for that round. A 3% rate increase corresponds to 2.913% less elapsed time. "
          f"The required net savings were {', '.join(f'{m:.3f}' for m in margins)} ms in rounds 1–3. "
          f"On the median round a 3% target is {median(totals)*1.03:.3f} output token/s. "
          f"Even at the ideal 200 MHz kernel time, meeting that round target requires removing "
          f"at least **{margins[mid] + cycles/200_000:.3f} ms** of current layer-0 gate/up "
          f"time across both prompts ({(margins[mid] + cycles/200_000)/34:.3f} ms per input position on average), plus all exposed integration overhead. The unknown D prevents "
          "a numerical full-model speedup prediction.\n")
    print(f"Board trace SHA-256 `{TRACE_SHA}`. Prefill top SHA-256 `{RTL_SHA}`. "
          "Times exclude disk/model loading and follow the frozen warm KHH1 request boundary. "
          "Seeded stalls are simulated, and the two clock assumptions carry no physical validation here.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("trace", "scalar", "b1", "b4", "b6", "b8"):
        parser.add_argument(name, type=Path)
    report(parser.parse_args())
