#!/usr/bin/env python3
"""Independent reference oracle for kv_hp_reader and kv_hp_dual_reader ('KHB1').

Generates deterministic per-lane 32-bit memory patterns, exact 4 KiB burst schedules,
expected byte/beat counts and 32-bit little-endian word XOR checksums for simulation
vectors, and verifies the 178,257,920-byte (Gemma token_embd / LM-head) chunked
safe-DMA-buffer schedule for the first KV260 physical trial.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path


GEMMA_LM_HEAD_BYTES = 178_257_920  # Exact byte size of token_embd.weight [640, 262144] Q8_0


def khb1_pattern_u32(lane: int, byte_addr: int) -> int:
    """Bit-exact 32-bit deterministic word generator shared with SystemVerilog and C."""
    salt = 0xA5A5F00D if lane else 0x5A5A0FF3
    x = (byte_addr ^ salt) & 0xFFFFFFFF
    x = (x ^ ((x << 13) & 0xFFFFFFFF)) & 0xFFFFFFFF
    x = (x ^ (x >> 17)) & 0xFFFFFFFF
    x = (x ^ ((x << 5) & 0xFFFFFFFF)) & 0xFFFFFFFF
    return (x + 0x9E3779B9) & 0xFFFFFFFF


def expected_bursts(base_addr: int, length_bytes: int, max_burst_beats: int = 16) -> list[tuple[int, int]]:
    """Return exact list of (araddr, arlen) bursts obeying 4 KiB page non-crossing."""
    assert base_addr % 16 == 0 and length_bytes > 0 and length_bytes % 16 == 0
    assert base_addr + length_bytes <= 0x8000_0000
    cur = base_addr
    rem_beats = length_bytes // 16
    bursts: list[tuple[int, int]] = []
    while rem_beats > 0:
        beat_in_4k = (cur & 0xFFF) >> 4
        beats_to_4k = 256 - beat_in_4k
        beats = min(rem_beats, max_burst_beats, beats_to_4k)
        arlen = beats - 1
        assert (cur >> 12) == ((cur + arlen * 16) >> 12)
        bursts.append((cur, arlen))
        cur += beats * 16
        rem_beats -= beats
    return bursts


def expected_xor_checksum(lane: int, base_addr: int, length_bytes: int) -> int:
    """Compute exact 32-bit XOR of all little-endian 32-bit words in [base_addr, base_addr + length_bytes)."""
    acc = 0
    for addr in range(base_addr, base_addr + length_bytes, 4):
        acc ^= khb1_pattern_u32(lane, addr)
    return acc


def plan_178mb_safe_dma_schedule(unique_buf_per_lane: int = 4 * 1024 * 1024) -> dict:
    """Plan chunked dual-port DMA passes covering >= 178,257,920 B via bounded contiguous CMA buffers."""
    assert unique_buf_per_lane % 4096 == 0
    base0 = 0x1000_0000
    base1 = base0 + unique_buf_per_lane
    pair_bytes = 2 * unique_buf_per_lane
    full_calls, rem_bytes = divmod(GEMMA_LM_HEAD_BYTES, pair_bytes)
    assert rem_bytes % 32 == 0
    tail_per_lane = rem_bytes // 2

    chk0_full = expected_xor_checksum(0, base0, unique_buf_per_lane)
    chk1_full = expected_xor_checksum(1, base1, unique_buf_per_lane)
    chk0_tail = expected_xor_checksum(0, base0, tail_per_lane) if tail_per_lane else 0
    chk1_tail = expected_xor_checksum(1, base1, tail_per_lane) if tail_per_lane else 0

    total_bytes = full_calls * pair_bytes + rem_bytes
    assert total_bytes == GEMMA_LM_HEAD_BYTES
    return {
        "target_bytes": GEMMA_LM_HEAD_BYTES,
        "unique_dma_bytes_per_lane": unique_buf_per_lane,
        "unique_dma_bytes_total": pair_bytes,
        "base0": f"0x{base0:08x}",
        "base1": f"0x{base1:08x}",
        "full_dual_calls": full_calls,
        "tail_dual_calls": 1 if tail_per_lane else 0,
        "tail_bytes_per_lane": tail_per_lane,
        "total_calls": full_calls + (1 if tail_per_lane else 0),
        "total_verified_bytes": total_bytes,
        "predeclared_full_chunk_checksum_hp0": f"0x{chk0_full:08x}",
        "predeclared_full_chunk_checksum_hp1": f"0x{chk1_full:08x}",
        "predeclared_tail_chunk_checksum_hp0": f"0x{chk0_tail:08x}",
        "predeclared_tail_chunk_checksum_hp1": f"0x{chk1_tail:08x}",
    }


def generate_sim_vectors() -> list[dict]:
    cases = [
        # 1. Single-port checksum sink, unaligned-to-4K crossing 3 pages (0x0FE0 .. 0x3040)
        {"name": "sp_4k_cross_sink", "mode": 0, "b0": 0x0000_0FE0, "l0": 0x0000_2060, "b1": 0xdead_bee0, "l1": 0, "stall_seed": 0},
        # 2. Dual-port line-rate checksum sink, 16 KiB per port (zero downstream stall -> line-rate BW check)
        {"name": "dp_linerate_sink_32k", "mode": 1, "b0": 0x0010_0000, "l0": 0x0000_4000, "b1": 0x0020_0000, "l1": 0x0000_4000, "stall_seed": 0},
        # 3. Single-port external compute stream with heavy stalls across 4 KiB boundaries
        {"name": "sp_compute_stalled", "mode": 2, "b0": 0x0030_0FD0, "l0": 0x0000_2050, "b1": 0, "l1": 0, "stall_seed": 0x13579BDF},
        # 4. Dual-port external compute stream, asymmetric lengths & heavy independent backpressure
        {"name": "dp_compute_asym_stall", "mode": 3, "b0": 0x0100_0FA0, "l0": 0x0000_5080, "b1": 0x0200_0FF0, "l1": 0x0000_3040, "stall_seed": 0x2468ACE1},
        # 5. Long sustained dual-port transfer: 64 KiB + 64 KiB = 128 KiB (8,192 beats, 512+ bursts) with stalls
        {"name": "dp_long_128k_stalled", "mode": 3, "b0": 0x1000_0F80, "l0": 0x0001_0000, "b1": 0x1040_0FC0, "l1": 0x0001_0000, "stall_seed": 0xCAFEBABE},
        # 6. Maximum DDR_LOW boundary edge (ends exactly at 0x8000_0000)
        {"name": "dp_ddr_low_top_edge", "mode": 1, "b0": 0x7FFF_EE00, "l0": 0x0000_1200, "b1": 0x7FFE_FF90, "l1": 0x0000_0170, "stall_seed": 0xA5300260},
    ]
    enriched = []
    for c in cases:
        dual = (c["mode"] & 1) == 1
        b0_bursts = expected_bursts(c["b0"], c["l0"])
        b1_bursts = expected_bursts(c["b1"], c["l1"]) if dual else []
        enriched.append({
            **c,
            "exp_bytes0": c["l0"],
            "exp_beats0": c["l0"] // 16,
            "exp_bursts0": len(b0_bursts),
            "exp_chk0": expected_xor_checksum(0, c["b0"], c["l0"]),
            "exp_bytes1": c["l1"] if dual else 0,
            "exp_beats1": (c["l1"] // 16) if dual else 0,
            "exp_bursts1": len(b1_bursts),
            "exp_chk1": expected_xor_checksum(1, c["b1"], c["l1"]) if dual else 0,
        })
    return enriched


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vectors-out", type=Path, required=True)
    parser.add_argument("--plan-out", type=Path, required=True)
    args = parser.parse_args()

    vectors = generate_sim_vectors()
    lines = []
    for v in vectors:
        lines.append(
            f"{v['name']} {v['mode']:x} {v['b0']:08x} {v['l0']:08x} "
            f"{v['b1']:08x} {v['l1']:08x} {v['stall_seed']:08x} "
            f"{v['exp_bytes0']:08x} {v['exp_beats0']:08x} {v['exp_bursts0']:08x} {v['exp_chk0']:08x} "
            f"{v['exp_bytes1']:08x} {v['exp_beats1']:08x} {v['exp_bursts1']:08x} {v['exp_chk1']:08x}"
        )
    args.vectors_out.write_text("\n".join(lines) + "\n")

    plan = plan_178mb_safe_dma_schedule()
    args.plan_out.write_text(json.dumps({"vectors": vectors, "trial_178mb_plan": plan}, indent=2) + "\n")


if __name__ == "__main__":
    main()
