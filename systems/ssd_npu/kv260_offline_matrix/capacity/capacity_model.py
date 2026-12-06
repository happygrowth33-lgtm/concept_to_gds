"""Compute standalone component rooflines. Requires Python 3, no packages."""
import csv
import itertools
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FREQUENCIES_MHZ = (150, 175, 200, 640/3, 225, 250)
LANES = (16, 32, 64, 128, 256, 512)
MEMORY_CAPS = {
    "two_port_head_anchor": 6.751124601559317,
    "hypothetical_sustained": 12.0,
    "raw_ddr_ceiling": 19.2,
}


def workloads():
    for queries in (1, 8, 32):
        weight_count = 18 * 3 * 640 * 2048
        yield dict(kernel="ffn_dense_q8", query_positions=queries, context=0,
                   useful_macs=weight_count*queries,
                   streamed_bytes=weight_count//32*34,
                   q8_scale_blocks=weight_count//32*queries, softmax_scores=0)
    for context in (32, 128, 512, 1024):
        visible = 15 * min(context, 512) + 3 * context
        yield dict(kernel="attention_qk_pv", query_positions=1, context=context,
                   useful_macs=visible*256*2*4, streamed_bytes=visible*256*2*2,
                   q8_scale_blocks=0, softmax_scores=visible*4)


def scenario(work, mhz, ports, efficiency, cap_name, lanes):
    wire = ports * 16 * mhz / 1000
    cap = MEMORY_CAPS[cap_name]
    supplied = min(cap, wire*efficiency)
    intensity = work["useful_macs"] / work["streamed_bytes"]
    memory_rate = intensity*supplied
    compute_rate = lanes*mhz/1000
    knee = memory_rate*1000/mhz
    roof = min(memory_rate, compute_rate)
    group_ms = work["useful_macs"] / (roof*1e6)
    if abs(compute_rate - memory_rate) < 1e-9:
        limiter = "balanced"
    elif compute_rate < memory_rate:
        limiter = "compute"
    else:
        limiter = "memory"
    return dict(**work, MHz=mhz, hp_ports=ports, useful_mac_per_cycle=lanes,
                hp_efficiency=efficiency, memory_cap_case=cap_name,
                cap_GB_s=cap, hp_wire_GB_s=wire, useful_GB_s=supplied,
                intensity_MAC_per_byte=intensity, knee_MAC_per_cycle=knee,
                offered_compute_GMAC_s=compute_rate, memory_roof_GMAC_s=memory_rate,
                useful_roof_GMAC_s=roof, limit=limiter, group_floor_ms=group_ms,
                per_position_floor_ms=group_ms/work["query_positions"])


def check(rows):
    assert len(rows) == 7*6*2*3*3*6
    f1, f8, f32, a32, _, a512, a1024 = list(workloads())
    assert (f1["useful_macs"], f1["streamed_bytes"]) == (70_778_880, 75_202_560)
    assert f8["streamed_bytes"] == f1["streamed_bytes"] == f32["streamed_bytes"]
    assert f32["useful_macs"] == 32*f1["useful_macs"]
    assert a32["softmax_scores"] == 2304
    assert a512["streamed_bytes"] == 9_437_184
    assert a1024["streamed_bytes"] - a512["streamed_bytes"] == 512*3*1024
    assert a1024["useful_macs"] == a1024["streamed_bytes"]*2
    for work in (f1, f8, f32, a32):
        row = scenario(work, 200, 4, 1, "raw_ddr_ceiling", 16)
        assert row["limit"] == "compute" and row["useful_roof_GMAC_s"] == 3.2
    at_knee = scenario(a32, 200, 4, 1, "raw_ddr_ceiling", 128)
    assert at_knee["limit"] == "balanced" and at_knee["knee_MAC_per_cycle"] == 128
    capped = scenario(f1, 250, 4, 1, "hypothetical_sustained", 512)
    assert capped["useful_GB_s"] == 12 and capped["limit"] == "memory"
    for row in rows:
        stream_floor = row["streamed_bytes"]/(row["useful_GB_s"]*1e6)
        compute_floor = row["useful_macs"]/(row["MHz"]*row["useful_mac_per_cycle"]*1000)
        assert abs(row["group_floor_ms"] - max(stream_floor, compute_floor)) < 1e-8


if __name__ == "__main__":
    axes = itertools.product(workloads(), FREQUENCIES_MHZ, (2, 4), (0.5, 0.8, 1.0),
                             MEMORY_CAPS, LANES)
    rows = [scenario(*point) for point in axes]
    check(rows)
    with (ROOT / "capacity-matrix.csv").open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: format(value, ".10g") if isinstance(value, float) else value
                             for key, value in row.items()})
    print(f"PASS {len(rows)} roofline rows and directed corner checks")
