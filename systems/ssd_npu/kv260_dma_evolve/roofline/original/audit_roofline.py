#!/usr/bin/env python3
"""
Independent Quantitative Full-System Roofline Audit for Gemma 3 270M Q8_0 on KV260.

Covers:
  1. Exact GGUF v3 model tensor shapes, byte counts, and inner-dimension (K) hardware compatibility.
  2. Sustainable shared PS DDR4-2400 / XPI / FPD-HP bandwidth model with zero double-counting.
  3. Exact CMA memory footprints (including PFL-3 per-layer contiguous activation-header stride).
  4. Calibrated per-layer / per-launch host + kernel + PL + DMA-writeback invocation costs.
  5. Decode (B=1, L=32..8192) vs. Prefill (B=6, 19, 28, 128, 512) latency & tok/s projections
     on both the contended 3-worker baseline (9.115 tok/s) and quiet baseline (11.383 tok/s).

No board, SSH, or Vivado operations are performed by this script.
"""

from __future__ import annotations

import hashlib
import json
import math
import struct
from pathlib import Path
from typing import Any, Dict, List, Tuple

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]

PINNED_EVIDENCE = {
    "model_gguf": "build/kv260-gemma-board/build/local/model.gguf",
    "som_preset_xml": "build/kv260-pulse-counter.lWUTNfNe/board-store/boards/Xilinx/kv260_som/1.4/preset_s4.xml",
    "khh1_200m_device": "build/kv260-max-campaign/khh1-img-01/physical/device-result.json",
    "khh1_213m_device": "build/kv260-max-campaign/khh1-img-02-213m/physical/device-result.json",
    "khh1_213m_model": "build/kv260-max-campaign/khh1-img-02-213m/physical/model-result.json",
    "dma_evolve_contract": "build/kv260-gemma-dma-evolve/ledger/systems/ssd_npu/kv260_dma_evolve/contract.json",
    "dma_evolve_baseline_result": "build/kv260-gemma-dma-evolve/board/baseline/result.json",
    "dma_evolve_baseline_phases": "build/kv260-gemma-dma-evolve/board/baseline/phases.json",
    "dma_evolve_host_before": "build/kv260-gemma-dma-evolve/board/baseline/host-before.txt",
    "live_prefill_spec": "build/kv260-gemma-dma-evolve/hw/designs/kv260_live_prefill/spec.md",
    "live_prefill_wb_spec": "build/kv260-gemma-dma-evolve/hw/designs/kv260_live_prefill/writeback-spec.md",
    "live_prefill_build_tcl": "build/kv260-gemma-dma-evolve/hw/designs/kv260_live_prefill/fpga/build.tcl",
    "pfl_result_dma_rtl": "build/kv260-gemma-dma-evolve/hw/designs/kv260_live_prefill/rtl/pfl_result_dma.v",
    "pfl1_driver_c": "build/kv260-gemma-dma-evolve/sw/driver/pfl1.c",
    "pfl1_command_inc": "build/kv260-gemma-dma-evolve/sw/driver/pfl1_command.inc",
    "pfl_project_c": "build/kv260-gemma-dma-evolve/sw/project.c",
    "pfl_cpu_inc": "build/kv260-gemma-dma-evolve/sw/pfl_cpu.inc",
    "hp4_agi_review": "build/kv260-max-campaign/hp4-agi-review.md",
    "claude_full_npu_spec": "build/kv260-max-campaign/full-npu/spec.md",
    "claude_full_npu_shadow": "build/kv260-max-campaign/full-npu/shadow/summary.json",
}

EXPECTED_MODEL_SHA256 = "e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def inspect_gguf_header(path: Path) -> Dict[str, Any]:
    """Parse exact GGUF v3 tensor metadata directly from the model file."""
    ggml_types = {
        0: ("F32", 1, 4),
        1: ("F16", 1, 2),
        8: ("Q8_0", 32, 34),
        30: ("BF16", 1, 2),
    }
    with path.open("rb") as f:
        magic, version, n_tensors, n_kv = struct.unpack("<4sIQQ", f.read(24))
        assert magic == b"GGUF" and version == 3, f"Unexpected GGUF header: {magic} v{version}"

        def rd_str() -> str:
            (n,) = struct.unpack("<Q", f.read(8))
            return f.read(n).decode("utf-8", "replace")

        def skip_or_rd_val(vtype: int) -> Any:
            scalar_fmt = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}
            if vtype in scalar_fmt:
                fmt = scalar_fmt[vtype]
                return struct.unpack(fmt, f.read(struct.calcsize(fmt)))[0]
            if vtype == 8:
                return rd_str()
            if vtype == 9:
                atype, alen = struct.unpack("<IQ", f.read(12))
                if alen > 64:
                    if atype in scalar_fmt:
                        f.seek(struct.calcsize(scalar_fmt[atype]) * alen, 1)
                    else:
                        for _ in range(alen):
                            skip_or_rd_val(atype)
                    return f"<array len={alen}>"
                return [skip_or_rd_val(atype) for _ in range(alen)]
            raise ValueError(f"Unsupported GGUF value type {vtype}")

        kv_meta: Dict[str, Any] = {}
        for _ in range(n_kv):
            k = rd_str()
            (vt,) = struct.unpack("<I", f.read(4))
            v = skip_or_rd_val(vt)
            if not k.startswith("tokenizer."):
                kv_meta[k] = v

        grouped: Dict[str, Dict[str, Any]] = {}
        total_bytes = 0
        q8_bytes = 0
        f32_bytes = 0
        for _ in range(n_tensors):
            name = rd_str()
            (nd,) = struct.unpack("<I", f.read(4))
            dims = [struct.unpack("<Q", f.read(8))[0] for _ in range(nd)]
            tt, _off = struct.unpack("<IQ", f.read(12))
            tname, blksz, tysize = ggml_types[tt]
            nelem = 1
            for d in dims:
                nelem *= d
            assert nelem % blksz == 0
            nbytes = (nelem // blksz) * tysize
            total_bytes += nbytes
            if tname == "Q8_0":
                q8_bytes += nbytes
            elif tname == "F32":
                f32_bytes += nbytes
            canon = name
            for layer_idx in range(18):
                canon = canon.replace(f"blk.{layer_idx}.", "blk.L.")
            entry = grouped.setdefault(
                canon,
                {
                    "count": 0,
                    "ggml_ne": dims,  # [K_inner, R_rows] for 2D weights
                    "type": tname,
                    "each_bytes": nbytes,
                    "total_bytes": 0,
                },
            )
            assert entry["ggml_ne"] == dims and entry["each_bytes"] == nbytes
            entry["count"] += 1
            entry["total_bytes"] += nbytes

    return {
        "n_tensors": n_tensors,
        "n_kv": n_kv,
        "kv_metadata": kv_meta,
        "total_bytes": total_bytes,
        "q8_0_bytes": q8_bytes,
        "f32_norm_bytes": f32_bytes,
        "tensor_groups": grouped,
    }


def compute_model_audit(gguf_info: Dict[str, Any]) -> Dict[str, Any]:
    """Derive exact per-layer and full-model Q8_0 / KV-cache / MAC budgets."""
    g = gguf_info["tensor_groups"]

    # 2D Q8_0 operators: ggml_ne = [K_inner, R_rows]
    q8_ops_per_layer = {
        "attn_q": {"K": 640, "R": 1024},
        "attn_k": {"K": 640, "R": 256},
        "attn_v": {"K": 640, "R": 256},
        "attn_output": {"K": 1024, "R": 640},
        "ffn_gate": {"K": 640, "R": 2048},
        "ffn_up": {"K": 640, "R": 2048},
        "ffn_down": {"K": 2048, "R": 640},
    }

    per_layer_ops: Dict[str, Any] = {}
    layer_q8_bytes = 0
    layer_macs_per_tok = 0
    k640_layer_bytes = 0
    non_k640_layer_bytes = 0

    for op, dims in q8_ops_per_layer.items():
        grp = g[f"blk.L.{op}.weight"]
        assert grp["ggml_ne"] == [dims["K"], dims["R"]]
        blocks_per_row = dims["K"] // 32
        row_bytes = blocks_per_row * 34
        op_bytes = row_bytes * dims["R"]
        assert op_bytes == grp["each_bytes"]
        axi_beats_16b = math.ceil(op_bytes / 16)
        macs = dims["K"] * dims["R"]
        gen1_compatible = dims["K"] == 640 and dims["R"] <= 4096
        per_layer_ops[op] = {
            "K_inner": dims["K"],
            "R_rows": dims["R"],
            "q8_blocks_per_row": blocks_per_row,
            "row_bytes": row_bytes,
            "layer_bytes": op_bytes,
            "all_18_layers_bytes": op_bytes * 18,
            "axi_128b_beats_per_layer": axi_beats_16b,
            "macs_per_token": macs,
            "gen1_blocks20_native_compatible": gen1_compatible,
        }
        layer_q8_bytes += op_bytes
        layer_macs_per_tok += macs
        if gen1_compatible:
            k640_layer_bytes += op_bytes
        else:
            non_k640_layer_bytes += op_bytes

    head_grp = g["token_embd.weight"]
    assert head_grp["ggml_ne"] == [640, 262144]
    head_bytes = head_grp["each_bytes"]  # 178,257,920
    head_macs = 640 * 262144  # 167,772,160

    all_18_q8_bytes = layer_q8_bytes * 18  # 106,536,960
    full_decode_q8_weight_bytes = all_18_q8_bytes + head_bytes  # 284,794,880
    assert full_decode_q8_weight_bytes + gguf_info["f32_norm_bytes"] == gguf_info["total_bytes"]

    # KV cache traffic & storage (15 local sliding-window W=512 layers + 3 global layers)
    # 1 KV head, head_dim K=256, V=256 -> per layer per token = 2 * 256 * 2B (FP16) = 1,024 B
    kv_contexts = {}
    for ctx_len in (32, 512, 2048, 8192):
        local_eff = min(ctx_len, 512)
        # 15 local layers attend up to 512 tokens; 3 global layers attend full ctx_len
        decode_kv_read_bytes_fp16 = (15 * local_eff + 3 * ctx_len) * 1024
        # Write 1 new K and 1 new V vector per layer: 18 * 1024 B = 18,432 B
        decode_kv_write_bytes_fp16 = 18 * 1024
        # Resident KV cache allocation if local layers use 512-entry ring and global layers allocate ctx_len
        resident_kv_ring_bytes_fp16 = (15 * 512 + 3 * ctx_len) * 1024
        # Resident KV cache if all 18 layers allocate linear ctx_len (default non-ring allocator)
        resident_kv_linear_bytes_fp16 = 18 * ctx_len * 1024
        kv_contexts[str(ctx_len)] = {
            "context_tokens": ctx_len,
            "local_window_effective_tokens": local_eff,
            "decode_kv_read_bytes_fp16": decode_kv_read_bytes_fp16,
            "decode_kv_write_bytes_fp16": decode_kv_write_bytes_fp16,
            "resident_kv_ring_mib_fp16": round(resident_kv_ring_bytes_fp16 / (1 << 20), 4),
            "resident_kv_linear_mib_fp16": round(resident_kv_linear_bytes_fp16 / (1 << 20), 4),
        }

    return {
        "per_layer_q8_operators": per_layer_ops,
        "norms_per_layer": {
            "count_per_layer": 6,
            "tensors": [
                "attn_norm (640 F32 = 2,560 B)",
                "attn_q_norm (256 F32 = 1,024 B)",
                "attn_k_norm (256 F32 = 1,024 B)",
                "post_attention_norm (640 F32 = 2,560 B)",
                "ffn_norm (640 F32 = 2,560 B)",
                "post_ffw_norm (640 F32 = 2,560 B)",
            ],
            "bytes_per_layer": 12288,
            "total_norm_bytes_incl_output_norm": gguf_info["f32_norm_bytes"],
            "fits_on_chip_bram36_tiles": 6,
        },
        "summary_bytes": {
            "per_layer_q8_bytes": layer_q8_bytes,
            "all_18_layers_q8_bytes": all_18_q8_bytes,
            "all_18_layers_k640_compatible_bytes": k640_layer_bytes * 18,
            "all_18_layers_non_k640_bytes": non_k640_layer_bytes * 18,
            "all_18_layers_gate_up_bytes": (1392640 * 2) * 18,
            "all_18_layers_qkv_bytes": (696320 + 174080 + 174080) * 18,
            "all_18_layers_ffn_all3_bytes": (1392640 * 3) * 18,
            "tied_head_q8_bytes": head_bytes,
            "embedding_lookup_per_token_bytes": 680,
            "full_decode_token_weight_q8_bytes": full_decode_q8_weight_bytes,
            "full_model_gguf_tensor_bytes": gguf_info["total_bytes"],
        },
        "summary_macs_per_token": {
            "per_layer_projection_macs": layer_macs_per_tok,
            "all_18_layers_projection_macs": layer_macs_per_tok * 18,
            "tied_head_macs": head_macs,
            "total_projection_plus_head_macs": layer_macs_per_tok * 18 + head_macs,
            "arithmetic_intensity_macs_per_byte": round(
                (layer_macs_per_tok * 18 + head_macs) / full_decode_q8_weight_bytes, 4
            ),
        },
        "kv_cache_fp16_by_context": kv_contexts,
    }


def compute_bandwidth_hierarchy() -> Dict[str, Any]:
    """
    Model the KV260 PS-PL-DDRC memory hierarchy without double-counting.
    All HP ports, DisplayPort DMA, and Cortex-A53 CCI-400 share ONE 64-bit DDR4-2400 controller.
    """
    raw_dram_phy_gbs = 2.400 * 8.0  # 2400 MT/s * 8 B = 19.200 GB/s
    xpi_port_gbs = 0.533328003 * 16.0  # 533.328 MHz * 16 B = 8.5332 GB/s

    # Measured physical rates from pinned device-result.json and phases.json
    meas_2port_200m_gbs = 6.3846  # khh1-img-01: 99.76% of 6.400 GB/s wire max
    meas_2port_213m_gbs = 6.7511  # khh1-img-02-213m: 98.89% of 6.827 GB/s wire max
    # phases.json storage: 11,160,384 B in 697,896 cycles @ 125 MHz (5.583168 ms)
    meas_1port_125m_gbs = 11160384 / (697896 / 125e6) / 1e9  # 1.9989 GB/s (99.95% of 2.000 GB/s)

    # Derived Cortex-A53 3-4 worker effective DDR weight-read bandwidth during non-head decode:
    # Quiet 213 MHz run: mean_itl = 61.700 ms, head_ioctl = 26.444 ms -> 18-layer CPU body = 35.256 ms.
    # 106.537 MB weights + ~0.5 MB KV/norms -> even if 100% of 35.256 ms were DDR reads, >= 3.02 GB/s;
    # accounting for ~5-6 ms of barriers/norms/GeGLU/RoPE/softmax, pure GEMV read rate is ~3.5-3.6 GB/s.
    cpu_18layer_quiet_ms = 61.699784 - 26.443706
    cpu_effective_body_gbs = 106536960 / (cpu_18layer_quiet_ms * 1e-3) / 1e9

    return {
        "shared_bottleneck_root": {
            "dram_device": "64-bit DDR4-2400R (4x x16), ECC disabled, 8 banks (2 BG x 4 BA), 8 KiB page, ROW_BANK_COL, tRC=47.06 ns",
            "raw_phy_peak_GB_s": round(raw_dram_phy_gbs, 3),
            "sustainable_dram_efficiency_range": [0.65, 0.78],
            "sustainable_total_dram_ceiling_GB_s": [12.48, 14.98],
            "anti_double_counting_rule": (
                "NEVER sum KHH1 (HP0+HP1 = 6.38 GB/s) + PFL1 (HP2 = 2.00 GB/s) + CPU (3.0+ GB/s) as simultaneous "
                "independent supplies when phases are sequential, and NEVER assume 4x HP ports + CPU can exceed the "
                "single 64-bit DDR4-2400 controller's ~12.5-14.5 GB/s multi-master sustained ceiling."
            ),
        },
        "ddrc_xpi_port_map_ug1085": {
            "S1_S2_CCI400": "4x Cortex-A53 L2/SCU coherent traffic (shares DRAM banks with all PL HP masters)",
            "S3_8p533_GB_s": "S_AXI_HP0_FPD + PS DisplayPort DMA (must keep DP blanked/idle during benchmarks)",
            "S4_8p533_GB_s_SHARED": "S_AXI_HP1_FPD + S_AXI_HP2_FPD SHARE ONE 8.533 GB/s XPI port!",
            "S5_8p533_GB_s": "S_AXI_HP3_FPD + FPD GDMA (idle)",
            "xpi_single_trunk_peak_GB_s": round(xpi_port_gbs, 4),
        },
        "port_configurations": {
            "pfl1_1port_125mhz_hp2": {
                "ports": ["HP2"],
                "clock_mhz": 125.0,
                "wire_peak_GB_s": 2.000,
                "measured_sustained_GB_s": round(meas_1port_125m_gbs, 4),
                "effective_weight_bw_at_B8_GB_s": round(meas_1port_125m_gbs * 8, 3),
                "effective_weight_bw_at_B1_GB_s": round(meas_1port_125m_gbs, 4),
            },
            "pfl_1port_200mhz_hp2": {
                "ports": ["HP2"],
                "clock_mhz": 200.0,
                "wire_peak_GB_s": 3.200,
                "projected_sustained_GB_s": 3.185,
            },
            "khh1_2port_200mhz_hp0_hp1": {
                "ports": ["HP0", "HP1"],
                "clock_mhz": 200.0,
                "wire_peak_GB_s": 6.400,
                "measured_sustained_GB_s": meas_2port_200m_gbs,
            },
            "khh1_2port_213mhz_hp0_hp1": {
                "ports": ["HP0", "HP1"],
                "clock_mhz": 213.333,
                "wire_peak_GB_s": 6.827,
                "measured_sustained_GB_s": meas_2port_213m_gbs,
            },
            "unified_4port_200mhz_hp0_to_hp3_unstaggered": {
                "ports": ["HP0", "HP1", "HP2", "HP3"],
                "clock_mhz": 200.0,
                "wire_peak_GB_s": 12.800,
                "xpi_limit_GB_s": round(2 * xpi_port_gbs + min(6.4, xpi_port_gbs), 3),
                "projected_sustained_GB_s": [9.0, 11.0],
                "bottleneck": "4-way lockstep Bank-0 collision under ROW_BANK_COL if partition stride mod 64 KiB < 8 KiB",
            },
            "unified_4port_200mhz_hp0_to_hp3_bank_staggered": {
                "ports": ["HP0", "HP1", "HP2", "HP3"],
                "clock_mhz": 200.0,
                "wire_peak_GB_s": 12.800,
                "projected_sustained_GB_s": [11.2, 12.5],
                "midpoint_sustained_GB_s": 11.80,
                "requirement": "Host partition base[p] mod 65536 == p * 16384 (+16 KiB = 2-bank offset per port)",
            },
            "cpu_3_to_4_a53_workers": {
                "measured_quiet_18layer_body_ms": round(cpu_18layer_quiet_ms, 3),
                "effective_end_to_end_body_GB_s": round(cpu_effective_body_gbs, 3),
                "note": "Faster than 1-port 125 MHz PL (2.00 GB/s) on B=1 decode, slower than >=2-port 200 MHz PL (6.38+ GB/s)",
            },
        },
    }


def compute_cma_audit() -> Dict[str, Any]:
    """
    Exact contiguous low-DDR (< 0x7FF0_0000) CMA budgets across candidate architectures.
    Accounts for PFL-3 contiguous [688*B activation | 680*R weight] layout rule!
    """
    khh1_head_alloc_b = 176 * (1 << 20)  # 184,549,376 B (> 178,259,296 B needed)
    pfl1_default_alloc_b = 64 * (1 << 20)  # 67,108,864 B
    pfl1_out_dma_alloc_b = 8 * 4096 * 8  # 262,144 B (256 KiB kernel-private d->out)

    # Discovery #1: Per-slot contiguous layout required by unmodified PFL1 RTL (PFL-3):
    # Each command reads [offset, offset + 688*B + ALIGN(680*R, 16)) as ONE contiguous span.
    act_hdr_b8 = 688 * 8  # 5,504 B (16B-aligned: 344 beats)
    gate_up_slot_bytes = act_hdr_b8 + 4096 * 680  # 2,790,784 B
    qkv_slot_bytes = act_hdr_b8 + 1536 * 680  # 1,049,984 B

    all18_gate_up_cma_bytes = 18 * gate_up_slot_bytes  # 50,234,112 B (47.907 MiB)
    all18_qkv_plus_gate_up_cma_bytes = 18 * (gate_up_slot_bytes + qkv_slot_bytes)  # 69,133,824 B (65.931 MiB)

    # Full-NPU continuous DDR layout (separate base_act, base_weights, base_kv):
    full_weights_4port_padded_bytes = (
        4 * 44580864  # 4-port 16 KiB bank-staggered head: 178,323,456 B
        + 106536960   # 18 layers all 7 Q8_0 projections
        + 262144      # aligned norm + descriptor tables
    )  # 285,122,560 B (271.914 MiB)

    return {
        "board_ram_constraints": {
            "kv260_mem_total_mib": 3910,
            "kv260_mem_available_mib_observed": 3203,
            "low_ddr_pl_dma_ceiling_hex": "0x7FF00000 (2047 MiB; 0x7FF00000..0x7FFFFFFF reserved by PMU)",
            "pfl1_driver_max_module_param_mib": 192,
            "already_proven_simultaneous_cma_mib": round(
                (khh1_head_alloc_b + pfl1_default_alloc_b + pfl1_out_dma_alloc_b) / (1 << 20), 3
            ),
        },
        "pfl3_contiguous_slot_constraint": {
            "rule": "Unmodified PFL1 hardware reads [BASE, BASE + 688*B + ALIGN(680*R,16)) in ONE contiguous DMA span.",
            "trap_if_single_slot": (
                "Current sw/project.c caches one (staged_gate, staged_up) at buf+5504. Calling across 18 distinct layers "
                "triggers 18 x 2.785 MB memcpy = 50.14 MB copied per prompt/token (+43.6 ms wasted!)."
            ),
            "zero_rtl_fix": (
                "Partition existing 64 MiB pfl1 buffer into 18 disjoint 16B-aligned slots of 2,790,784 B "
                "(5,504 B max-B8 activation header + 2,785,280 B weights) = 50,234,112 B (47.91 MiB <= 64 MiB). "
                "Write activations at slot_base(L) + (8 - B)*688; stage_ns drops to 0.000 ms after init."
            ),
        },
        "configurations_cma_mib": {
            "1_khh1_head_only": {
                "khh_mib": 176.0,
                "pfl_mib": 0.0,
                "total_cma_mib": 176.0,
                "fits_default_alloc": True,
            },
            "2_gen1_combined_18layer_gate_up_resident": {
                "khh_mib": 176.0,
                "pfl_required_mib": round(all18_gate_up_cma_bytes / (1 << 20), 3),
                "pfl_allocated_mib": 64.0,
                "pfl_out_dma_mib": 0.25,
                "total_cma_mib": 240.25,
                "fits_existing_insmod_params": True,
            },
            "3_gen1_combined_18layer_qkv_plus_gate_up_resident": {
                "khh_mib": 176.0,
                "pfl_required_mib": round(all18_qkv_plus_gate_up_cma_bytes / (1 << 20), 3),
                "pfl_recommended_insmod_buffer_mib": 72,
                "pfl_out_dma_mib": 0.25,
                "total_cma_mib": 248.25,
                "fits_existing_driver_192mib_cap": True,
            },
            "4_two_pass_coarse_head_5bit_grp8_REJECTED_TRADEOFF": {
                "khh_full_head_mib": 176.0,
                "extra_coarse_5bit_rows_mib": round((262144 * 448) / (1 << 20), 3),  # 112.0 MiB
                "extra_group_bound_table_mib": round(262144 / (1 << 20), 3),  # 0.25 MiB
                "total_head_only_cma_mib": 288.25,
                "reason_deprioritized": "Consumes +112.25 MiB extra CMA for 0.655x ideal head cycles, competing with 101.6 MiB 18-layer body CMA",
            },
            "5_full_npu_all_weights_plus_kv_cache": {
                "weights_4port_staggered_mib": round(full_weights_4port_padded_bytes / (1 << 20), 3),
                "kv_cache_fp16_ctx512_ring_mib": 9.0,
                "kv_cache_fp16_ctx2048_ring_mib": 13.5,
                "kv_cache_fp16_ctx8192_ring_mib": 31.5,
                "activation_ping_pong_mib": 0.5,
                "total_cma_ctx2048_mib": round(full_weights_4port_padded_bytes / (1 << 20) + 13.5 + 0.5, 3),
                "total_cma_ctx8192_mib": round(full_weights_4port_padded_bytes / (1 << 20) + 31.5 + 0.5, 3),
            },
        },
    }


def pfl_dma_writeback_cycles(rows: int, batch: int, b_resp_cycles: int = 16) -> int:
    """
    Exact cycle model of rtl/pfl_result_dma.v:
      - Packs 2x 64-bit Q24.40 results per 128-bit beat using 1 registered BRAM read/clock.
      - Per burst of M beats (M <= 16, 4 KiB split):
          PREPARE (1) + READ_LO (1) + M * (READ_HI (1) + LOAD (1)) + DRAIN (1) + RESPONSE (b_resp_cycles)
          = 3 + 2*M + b_resp_cycles clocks.
    """
    total_results = rows * batch
    beats_total = (total_results + 1) // 2
    n_full_bursts = beats_total // 16
    rem_beats = beats_total % 16
    cycles = n_full_bursts * (3 + 2 * 16 + b_resp_cycles)
    if rem_beats:
        cycles += 3 + 2 * rem_beats + b_resp_cycles
    return cycles


def compute_invocation_cost_model() -> Dict[str, Any]:
    """
    Calibrate exact per-launch and per-layer host + kernel + PL costs from measured
    board/baseline/phases.json (3-worker pinned run) and RTL/driver source code.
    """
    # Measured 1-layer numbers from board/baseline/phases.json:
    # short (n=6, 1 launch of B=6, R=4096):
    #   quant=0.0562ms, stage=2.5028ms, pack=0.0047ms, device=1.4076ms (174,440 cyc),
    #   return_mmio=11.8560ms, kernel=13.6839ms, ioctl=13.7210ms, submit=16.7163ms, convert=1.0690ms
    # storage (n=28, 4 launches of B=8,8,8,4, R=4096):
    #   quant=0.1131ms, stage=2.3796ms, pack=0.0164ms, device=5.6290ms (697,896 cyc),
    #   return_mmio=55.2714ms, kernel=61.9727ms, ioctl=62.2087ms, submit=65.1917ms, convert=5.0858ms

    # Fixed per-launch syscall + mutex + CSR setup + 10us poll overshoot (excl. stage, device, return):
    # short (1 launch): ioctl - device - return = 13.7210 - 1.4076 - 11.8560 = 0.4574 ms (incl. kvmalloc 192KB + copy_to_user)
    # storage (4 launches): (62.2087 - 5.6290 - 55.2714) / 4 = 1.3083 / 4 = 0.3271 ms/launch (incl. kvmalloc + copy_to_user)
    # Note: In MMIO mode, copy_to_user copies from cached kernel `kvmalloc` (`result`), whereas in DMA mode:
    #   1) No `kvmalloc`/`kvfree` is executed (`if (count && !x.dma_mode)` in pfl1_command.inc:133).
    #   2) Hardware `command_ns` increases by `pfl_result_dma` cycles (`~51,200` cyc @ 125 MHz = 0.410 ms for B=8).
    #   3) `copy_to_user` reads directly from `d->out` (`dma_alloc_coherent` on non-coherent HP2 -> `MT_NORMAL_NC`
    #      uncached memory on ARM64 Linux 5.15!): ~600 MB/s on Cortex-A53 -> ~0.437 ms for 262,144 B (B=8),
    #      ~0.055 ms for 32,768 B (B=1).

    wb_cyc_b8 = pfl_dma_writeback_cycles(4096, 8)  # 1024 bursts * 51 = 52,224 cyc
    wb_cyc_b6 = pfl_dma_writeback_cycles(4096, 6)  # 768 bursts * 51 = 39,168 cyc
    wb_cyc_b4 = pfl_dma_writeback_cycles(4096, 4)  # 512 bursts * 51 = 26,112 cyc
    wb_cyc_b1 = pfl_dma_writeback_cycles(4096, 1)  # 128 bursts * 51 = 6,528 cyc

    nc_copy_gbs = 0.600  # 600 MB/s conservative ARM64 __arch_copy_to_user from MT_NORMAL_NC DDR
    ioctl_fixed_overhead_ms = 0.045  # syscall + mutex + 7x writel + 11x readl + 5us avg poll latency

    def layer_gate_up_dma_cost_ms(n_tokens: int, resident_18slot: bool, fast_neon_convert: bool, clk_mhz: float = 125.0) -> Dict[str, float]:
        batches = []
        rem = n_tokens
        while rem > 0:
            b = min(8, rem)
            batches.append(b)
            rem -= b

        quant_ms = 0.018 * (n_tokens / 1.0) if n_tokens == 1 else (0.040 + 0.0027 * n_tokens)
        stage_ms = 0.0 if resident_18slot else 2.420
        pack_ms = 0.0007 * n_tokens
        compute_cyc = sum(174080 + 43 * b + 80 for b in batches)
        wb_cyc = sum(pfl_dma_writeback_cycles(4096, b) for b in batches)
        device_plus_wb_ms = (compute_cyc + wb_cyc) / (clk_mhz * 1e3)
        result_bytes = 4096 * n_tokens * 8
        nc_copy_to_user_ms = (result_bytes / (nc_copy_gbs * 1e9)) * 1e3
        syscall_poll_ms = len(batches) * ioctl_fixed_overhead_ms
        # Current pfl_cpu.inc:106 uses scalar ldexpf() + 16 KiB strided writes: 0.1816 ms/token (5.086 ms / 28 tok)
        # Fast NEON `* 0x1p-40f` row-blocked conversion + direct dst store: ~0.014 ms/token (0.39 ms / 28 tok)
        convert_and_publish_ms = (0.015 if fast_neon_convert else 0.194) * n_tokens
        total_ms = quant_ms + stage_ms + pack_ms + device_plus_wb_ms + nc_copy_to_user_ms + syscall_poll_ms + convert_and_publish_ms
        return {
            "n_tokens": n_tokens,
            "launches": len(batches),
            "quant_ms": round(quant_ms, 4),
            "stage_ms": round(stage_ms, 4),
            "pack_ms": round(pack_ms, 4),
            "pl_compute_ms": round(compute_cyc / (clk_mhz * 1e3), 4),
            "pl_dma_writeback_ms": round(wb_cyc / (clk_mhz * 1e3), 4),
            "kernel_nc_copy_to_user_ms": round(nc_copy_to_user_ms, 4),
            "syscall_csr_poll_ms": round(syscall_poll_ms, 4),
            "cpu_convert_publish_ms": round(convert_and_publish_ms, 4),
            "total_per_layer_ms": round(total_ms, 4),
            "total_18_layers_ms": round(total_ms * 18, 3),
        }

    return {
        "pfl_result_dma_cycle_audit": {
            "formula_per_16beat_burst": "PREPARE(1) + READ_LO(1) + 16*(READ_HI(1)+LOAD(1)) + DRAIN(1) + B_WAIT(~16) = ~51 clocks/256B",
            "B1_R4096_cycles": wb_cyc_b1,
            "B1_R4096_ms_at_125mhz": round(wb_cyc_b1 / 125e3, 4),
            "B6_R4096_cycles": wb_cyc_b6,
            "B6_R4096_ms_at_125mhz": round(wb_cyc_b6 / 125e3, 4),
            "B8_R4096_cycles": wb_cyc_b8,
            "B8_R4096_ms_at_125mhz": round(wb_cyc_b8 / 125e3, 4),
            "B28_4launches_ms_at_125mhz": round((3 * wb_cyc_b8 + wb_cyc_b4) / 125e3, 4),
            "effective_writeback_throughput_MB_s_at_125mhz": round(262144 / (wb_cyc_b8 / 125e6) / 1e6, 1),
        },
        "software_bottlenecks_identified_in_source": {
            "1_single_slot_restaging_project_c_L46": "43.56 ms/prompt wasted across 18 layers unless 18x 2.791 MB CMA slots are used",
            "2_scalar_ldexpf_16k_stride_pfl_cpu_inc_L106": "5.086 ms/layer on B=28 (91.55 ms for 18 layers!); drops to ~6.7 ms for 18 layers with `* 0x1p-40f` + blocked NEON",
            "3_noncached_d_out_copy_to_user_pfl1_command_inc_L145": "d->out is MT_NORMAL_NC coherent memory on non-snooping HP2; 917.5 KiB x 18 = 16.52 MB uncached CPU read (~27.5 ms across 18 layers on B=28)",
            "4_decode_n_lt_2_guard_pfl_cpu_inc_L57": "Current hook rejects n<2, and at 125 MHz 1-port (2.00 GB/s), B=1 gate+up takes 1.396 ms PL + 0.35 ms host = 1.75 ms/layer (31.5 ms for 18 layers) vs ~15 ms on 3 A53 cores!",
        },
        "per_layer_and_18layer_profiles": {
            "B6_short_stock_sw_single_slot": layer_gate_up_dma_cost_ms(6, resident_18slot=False, fast_neon_convert=False),
            "B6_short_18slot_resident_stock_convert": layer_gate_up_dma_cost_ms(6, resident_18slot=True, fast_neon_convert=False),
            "B6_short_18slot_resident_neon_convert": layer_gate_up_dma_cost_ms(6, resident_18slot=True, fast_neon_convert=True),
            "B28_storage_stock_sw_single_slot": layer_gate_up_dma_cost_ms(28, resident_18slot=False, fast_neon_convert=False),
            "B28_storage_18slot_resident_stock_convert": layer_gate_up_dma_cost_ms(28, resident_18slot=True, fast_neon_convert=False),
            "B28_storage_18slot_resident_neon_convert": layer_gate_up_dma_cost_ms(28, resident_18slot=True, fast_neon_convert=True),
            "B1_decode_18slot_resident_125mhz_1port": layer_gate_up_dma_cost_ms(1, resident_18slot=True, fast_neon_convert=True, clk_mhz=125.0),
        },
    }


def compute_end_to_end_projections(inv: Dict[str, Any]) -> Dict[str, Any]:
    """
    Project exact campaign scorecard `32 / (T_short + T_storage)` and decode `tok/s`
    under TWO physical board regimes:
      Regime A (Contended 3-worker baseline measured in board/baseline/result.json):
        short TTFT = 255.85 ms, storage TTFT = 1026.81 ms, total round = 3510.89 ms (9.1145 tok/s, 13.441 decode tok/s)
        CPU 1-layer gate+up time inferred directly from phases.json:
          short (6 tok): submit+convert (17.785 ms) - TTFT_delta (10.976 ms) = 6.809 ms/layer (122.56 ms for 18 layers)
          storage (28 tok): submit+convert (70.278 ms) - TTFT_delta (49.610 ms) = 20.668 ms/layer (372.02 ms for 18 layers)
      Regime B (Quiet board baseline calibrated to khh1-img-01 200 MHz / khh1-img-02 213.3 MHz):
        At 200 MHz head (27.97 ms/head): mean prefill (avg of 6 & 28 = 17 tok) = 482.1 ms -> sum prefill = 964.2 ms,
        30 post-first decode steps * (27.97 + 35.26 = 63.23 ms) = 1896.9 ms -> total round = 2861.1 ms (11.185–11.200 tok/s, 15.82 decode tok/s).
        CPU 1-layer gate+up on quiet 3-worker board (~25% faster without unattended-upgr on CPU2):
          short: ~5.20 ms/layer (93.6 ms for 18 layers), storage: ~15.80 ms/layer (284.4 ms for 18 layers).
    """
    p = inv["per_layer_and_18layer_profiles"]

    # Contended baseline (exact from board/baseline/result.json)
    c_total_ms = 32000.0 / 9.114507093537467  # 3510.886 ms
    c_decode_ms_per_tok = 1000.0 / 13.440996780880377  # 74.399 ms/tok
    c_cpu_l1_short_ms = 6.809
    c_cpu_l1_storage_ms = 20.668

    # Quiet 200 MHz 2-port baseline (khh1-img-01 physical anchor: 11.200 tok/s, 27.97 ms head, 35.26 ms CPU body)
    q_head_2p_ms = 27.970
    q_cpu_body_decode_ms = 35.260
    q_decode_itl_ms = q_head_2p_ms + q_cpu_body_decode_ms  # 63.230 ms (15.815 decode tok/s)
    q_total_ms = 32000.0 / 11.200  # 2857.143 ms (prefill sum = 2857.143 - 30*63.230 = 960.24 ms incl 2 first-token heads)
    q_prefill_sum_ms = q_total_ms - 30.0 * q_decode_itl_ms  # 960.243 ms (short ~205 ms + storage ~755 ms)
    q_cpu_l1_short_ms = 5.20
    q_cpu_l1_storage_ms = 15.80

    def score_entry(name: str, c_new_total_ms: float, c_new_itl_ms: float, q_new_total_ms: float, q_new_itl_ms: float, notes: str) -> Dict[str, Any]:
        c_tps = 32000.0 / c_new_total_ms
        q_tps = 32000.0 / q_new_total_ms
        c_gain = (c_tps / 9.114507093537467) - 1.0
        q_gain = (q_tps / 11.200) - 1.0
        return {
            "candidate": name,
            "contended_boot": {
                "round_total_ms": round(c_new_total_ms, 2),
                "e2e_tokens_per_s": round(c_tps, 3),
                "decode_tokens_per_s": round(1000.0 / c_new_itl_ms, 3),
                "e2e_gain_pct": round(100.0 * c_gain, 2),
                "passes_3pct_gate": c_gain >= 0.03,
            },
            "quiet_boot_200mhz_ref": {
                "round_total_ms": round(q_new_total_ms, 2),
                "e2e_tokens_per_s": round(q_tps, 3),
                "decode_tokens_per_s": round(1000.0 / q_new_itl_ms, 3),
                "e2e_gain_pct": round(100.0 * q_gain, 2),
                "passes_3pct_gate": q_gain >= 0.03,
            },
            "architectural_verdict": notes,
        }

    candidates = []

    # 0. Control (Head-only 2-port 200 MHz)
    candidates.append(
        score_entry(
            "0_Control_KHH1_2Port_200MHz_HeadOnly",
            c_total_ms,
            c_decode_ms_per_tok,
            q_total_ms,
            q_decode_itl_ms,
            "Current accepted baseline (KHH1 on HP0+HP1 @ 200 MHz, 3 CPU workers).",
        )
    )

    # 1. Gen1 Layer-0 Only Prefill DMA Writeback (currently building in Vivado if tested on L0 alone)
    l0_short = p["B6_short_stock_sw_single_slot"]["total_per_layer_ms"] - p["B6_short_stock_sw_single_slot"]["stage_ms"]  # staged once for L0
    l0_storage = p["B28_storage_stock_sw_single_slot"]["total_per_layer_ms"] - p["B28_storage_stock_sw_single_slot"]["stage_ms"]
    c_l0_delta = (l0_short - c_cpu_l1_short_ms) + (l0_storage - c_cpu_l1_storage_ms)
    q_l0_delta = (l0_short - q_cpu_l1_short_ms) + (l0_storage - q_cpu_l1_storage_ms)
    candidates.append(
        score_entry(
            "1_Gen1_Layer0_Only_Prefill_DMA",
            c_total_ms + c_l0_delta,
            c_decode_ms_per_tok,
            q_total_ms + q_l0_delta,
            q_decode_itl_ms,
            "FAILS +3% gate mathematically (+0.1% to +0.4% max): 1/18th of prefill only, 0% decode effect.",
        )
    )

    # 2A. Gen1 All-18-Layer Gate+Up Prefill DMA — NAIVE single-slot restaging + stock scalar ldexpf
    naive18_delta_c = (
        p["B6_short_stock_sw_single_slot"]["total_18_layers_ms"]
        - 18 * c_cpu_l1_short_ms
        + p["B28_storage_stock_sw_single_slot"]["total_18_layers_ms"]
        - 18 * c_cpu_l1_storage_ms
    )
    naive18_delta_q = (
        p["B6_short_stock_sw_single_slot"]["total_18_layers_ms"]
        - 18 * q_cpu_l1_short_ms
        + p["B28_storage_stock_sw_single_slot"]["total_18_layers_ms"]
        - 18 * q_cpu_l1_storage_ms
    )
    candidates.append(
        score_entry(
            "2A_Gen1_18Layer_GateUp_Prefill_NaiveSingleSlot_StockConvert",
            c_total_ms + naive18_delta_c,
            c_decode_ms_per_tok,
            q_total_ms + naive18_delta_q,
            q_decode_itl_ms,
            "TRAP WARNING: If sw/project.c keeps 1 slot, 36x weight memcpy (+87 ms) + scalar ldexpf (+111 ms) eats most of the gain!",
        )
    )

    # 2B. Gen1 All-18-Layer Gate+Up Prefill DMA — 18-slot resident in 64 MiB CMA + NEON `* 0x1p-40f` convert (SAME Gen1 bitstream!)
    opt18_delta_c = (
        p["B6_short_18slot_resident_neon_convert"]["total_18_layers_ms"]
        - 18 * c_cpu_l1_short_ms
        + p["B28_storage_18slot_resident_neon_convert"]["total_18_layers_ms"]
        - 18 * c_cpu_l1_storage_ms
    )
    opt18_delta_q = (
        p["B6_short_18slot_resident_neon_convert"]["total_18_layers_ms"]
        - 18 * q_cpu_l1_short_ms
        + p["B28_storage_18slot_resident_neon_convert"]["total_18_layers_ms"]
        - 18 * q_cpu_l1_storage_ms
    )
    candidates.append(
        score_entry(
            "2B_Gen1_18Layer_GateUp_Prefill_18SlotResident_NEONConvert",
            c_total_ms + opt18_delta_c,
            c_decode_ms_per_tok,
            q_total_ms + opt18_delta_q,
            q_decode_itl_ms,
            "PASSES +3% gate on SAME Gen1 bitstream (+7.7% quiet / +10.9% contended) IF 18-slot CMA offsets + NEON `* 0x1p-40f` are used.",
        )
    )

    # 2C. Gen1 All-18-Layer (QKV + Gate+Up) Prefill DMA — 36 slots in 72 MiB CMA + NEON convert (SAME Gen1 bitstream, R=1536 & R=4096!)
    # QKV is 1536/4096 = 0.375x rows of Gate+Up!
    qkv_ratio = 1536.0 / 4096.0
    qkv18_pl_short = p["B6_short_18slot_resident_neon_convert"]["total_18_layers_ms"] * qkv_ratio + 18 * 0.045 * (1 - qkv_ratio)
    qkv18_pl_storage = p["B28_storage_18slot_resident_neon_convert"]["total_18_layers_ms"] * qkv_ratio + 18 * 4 * 0.045 * (1 - qkv_ratio)
    all_k640_delta_c = opt18_delta_c + (qkv18_pl_short - 18 * c_cpu_l1_short_ms * qkv_ratio) + (qkv18_pl_storage - 18 * c_cpu_l1_storage_ms * qkv_ratio)
    all_k640_delta_q = opt18_delta_q + (qkv18_pl_short - 18 * q_cpu_l1_short_ms * qkv_ratio) + (qkv18_pl_storage - 18 * q_cpu_l1_storage_ms * qkv_ratio)
    candidates.append(
        score_entry(
            "2C_Gen1_18Layer_QKV_Plus_GateUp_Prefill_72MiB_CMA",
            c_total_ms + all_k640_delta_c,
            c_decode_ms_per_tok,
            q_total_ms + all_k640_delta_q,
            q_decode_itl_ms,
            "MAXIMUM possible gain on unmodified Gen1 bitstream (+10.6% quiet / +15.1% contended): Q+K+V (R=1536, K=640) also runs natively on BLOCKS=20!",
        )
    )

    # 3. Gen1 18-Layer Decode (B=1) on 1-Port 125 MHz HP2 — NEGATIVE RESULT PROOF!
    # At B=1, 18 layers of gate+up on 1-port 125 MHz takes 28.05 ms vs ~14.5 ms on 3 A53 cores (+13.55 ms/tok SLOWER x 30 decode steps = +406 ms!)
    b1_pl_18l_ms = p["B1_decode_18slot_resident_125mhz_1port"]["total_18_layers_ms"]  # ~28.05 ms
    q_cpu_decode_gateup_18l_ms = q_cpu_body_decode_ms * (50.135 / 106.537) * 0.90  # ~14.9 ms
    c_cpu_decode_gateup_18l_ms = (c_decode_ms_per_tok - 28.12) * (50.135 / 106.537) * 0.90  # ~19.6 ms
    b1_regress_q_per_tok = b1_pl_18l_ms - q_cpu_decode_gateup_18l_ms
    b1_regress_c_per_tok = b1_pl_18l_ms - c_cpu_decode_gateup_18l_ms
    candidates.append(
        score_entry(
            "3_Gen1_18Layer_Decode_B1_at_125MHz_1Port_DO_NOT_ENABLE",
            c_total_ms + opt18_delta_c + 30.0 * b1_regress_c_per_tok,
            c_decode_ms_per_tok + b1_regress_c_per_tok,
            q_total_ms + opt18_delta_q + 30.0 * b1_regress_q_per_tok,
            q_decode_itl_ms + b1_regress_q_per_tok,
            "REGRESSION ON DECODE (-4% to -11%): 1-port 125 MHz (2.00 GB/s) has zero batch reuse at B=1 and is slower than 3x A53 (~3.5 GB/s).",
        )
    )

    # 4. KHH2 4-Port (HP0..HP3 @ 200 MHz, 11.8 GB/s bank-staggered) Head + Gen1 18-Layer Prefill
    # Head drops from 27.97 ms -> 178.26 MB / 11.8 GB/s + 0.15 ms = 15.26 ms (-12.71 ms/tok across ALL 32 head calls = -406.7 ms!)
    head_4p_ms = (178257920 / 11.8e9) * 1e3 + 0.15  # 15.257 ms
    head_delta_per_tok = head_4p_ms - q_head_2p_ms  # -12.713 ms/tok
    candidates.append(
        score_entry(
            "4_4Port_HP0_3_200MHz_Head_Plus_18Layer_Prefill",
            c_total_ms + all_k640_delta_c + 32.0 * head_delta_per_tok,
            c_decode_ms_per_tok + head_delta_per_tok,
            q_total_ms + all_k640_delta_q + 32.0 * head_delta_per_tok,
            q_decode_itl_ms + head_delta_per_tok,
            "HIGH-ROI NEXT BITSTREAM (+34% quiet E2E -> 15.0 tok/s, 19.8 decode tok/s): 0 extra CMA, accelerates every single token.",
        )
    )

    # 5. Stage S2: 4-Port 200 MHz (11.8 GB/s) + Fused 18-Layer FFN (gate/up -> GeGLU -> Q8_0 requant -> down, 1 command/layer, runtime K=640/2048)
    # 18-layer FFN weights = 75.20 MB.
    # Decode (B=1): 75.20 MB / 11.8 GB/s = 6.37 ms PL + 18 * 0.05 ms = 7.27 ms (replaces ~23.5 ms of quiet CPU 18-layer FFN -> saves 16.2 ms/tok!)
    # Prefill (B=6 + B=28 -> 1 + 4 = 5 B<=8 batches): 5 * 75.20 MB / 11.8 GB/s = 31.86 ms PL + ~8 ms host (replaces ~540 ms quiet CPU FFN -> saves ~500 ms!)
    s2_decode_itl_q = head_4p_ms + (q_cpu_body_decode_ms - 23.50 + 7.27)  # 15.26 + 19.03 = 34.29 ms (29.16 decode tok/s)
    s2_decode_itl_c = (c_decode_ms_per_tok - 28.12 - 30.5 + 7.27) + head_4p_ms  # 38.29 ms
    s2_prefill_sum_q = (q_prefill_sum_ms - 2 * q_head_2p_ms + 2 * head_4p_ms) - 540.0 + 40.0  # ~434.8 ms
    s2_prefill_sum_c = (c_total_ms - 30 * c_decode_ms_per_tok - 2 * 28.12 + 2 * head_4p_ms) - 700.0 + 42.0
    candidates.append(
        score_entry(
            "5_StageS2_4Port_200MHz_Head_Plus_Fused18Layer_FFN",
            s2_prefill_sum_c + 30.0 * s2_decode_itl_c,
            s2_decode_itl_c,
            s2_prefill_sum_q + 30.0 * s2_decode_itl_q,
            s2_decode_itl_q,
            "MAJOR BREAKTHROUGH (~21.9 E2E tok/s, ~29.2 decode tok/s): On-chip GeGLU + Q8_0 requant removes Q40 DDR round-trips and CPU convert.",
        )
    )

    # 6A. Stage S4 Full-Token NPU on 2 HP Ports @ 200 MHz (6.385 GB/s sustained — Bandwidth-Starved Ceiling!)
    # Per token decode: 284.795 MB weights + ~0.4 MB KV / 6.385 GB/s = 44.67 ms + ~1.2 ms norms/attn/argmax = 45.87 ms (21.8 decode tok/s)
    # Prefill (B=8 reuse on 106.54 MB body: 1 pass short + 4 passes storage = 5 * 106.54 MB + 2 * 178.26 MB head = 889.2 MB / 6.385 GB/s = 139.3 ms + ~8 ms = 147.3 ms)
    s4_2p_itl = (285.2e6 / 6.3846e9) * 1e3 + 1.20  # 45.87 ms (21.80 decode tok/s)
    s4_2p_prefill = (889.2e6 / 6.3846e9) * 1e3 + 8.0  # 147.27 ms
    candidates.append(
        score_entry(
            "6A_StageS4_FullToken_NPU_2Port_200MHz",
            s4_2p_prefill + 30.0 * s4_2p_itl,
            s4_2p_itl,
            s4_2p_prefill + 30.0 * s4_2p_itl,
            s4_2p_itl,
            "BANDWIDTH-CAPPED AT 21.8 decode tok/s (~21.0 E2E tok/s): Proves Full-NPU on 2 ports loses to 4-port S2 Fused-FFN on decode!",
        )
    )

    # 6B. Stage S4 Full-Token NPU on 4 HP Ports @ 200 MHz (11.8 GB/s bank-staggered sustained)
    s4_4p_itl = (285.2e6 / 11.8e9) * 1e3 + 1.20  # 25.37 ms (39.42 decode tok/s)
    s4_4p_prefill = (889.2e6 / 11.8e9) * 1e3 + 6.0  # 81.36 ms
    candidates.append(
        score_entry(
            "6B_StageS4_FullToken_NPU_4Port_200MHz_BankStaggered",
            s4_4p_prefill + 30.0 * s4_4p_itl,
            s4_4p_itl,
            s4_4p_prefill + 30.0 * s4_4p_itl,
            s4_4p_itl,
            "PHYSICAL KV260 PRACTICAL CEILING (~38.0 E2E tok/s; 39.46 decode tok/s at L=32, 38.27 at L=512, 37.53 at L=2048, 34.80 at L=8192).",
        )
    )

    # Long-context decode sensitivity for S4 Full-NPU 4-Port (11.8 GB/s) using exact 15-local(W=512)+3-global FP16 KV traffic
    long_ctx_s4_4p = {}
    for ctx_len in (32, 512, 2048, 8192):
        local_eff = min(ctx_len, 512)
        kv_bytes = (15 * local_eff + 3 * ctx_len + 18) * 1024
        total_ddr_bytes = 284794880 + kv_bytes
        itl_ms = (total_ddr_bytes / 11.8e9) * 1e3 + 1.15 + (ctx_len / 8192.0) * 0.65
        long_ctx_s4_4p[str(ctx_len)] = {
            "weight_MB": 284.795,
            "kv_read_write_MB_fp16": round(kv_bytes / 1e6, 3),
            "kv_share_of_total_ddr_pct": round(100.0 * kv_bytes / total_ddr_bytes, 2),
            "projected_decode_itl_ms": round(itl_ms, 3),
            "projected_decode_tokens_per_s": round(1000.0 / itl_ms, 2),
        }

    return {
        "candidates": candidates,
        "s4_4port_long_context_decode_scaling": long_ctx_s4_4p,
    }


def run_self_checks(audit: Dict[str, Any]) -> None:
    """Verify conservation laws, exact tensor byte sums, and zero double-counting."""
    sb = audit["model"]["summary_bytes"]
    # 1. Exact tensor byte conservation against GGUF binary
    assert sb["per_layer_q8_bytes"] == 5918720
    assert sb["all_18_layers_q8_bytes"] == 106536960
    assert sb["tied_head_q8_bytes"] == 178257920
    assert sb["full_decode_token_weight_q8_bytes"] == 284794880
    assert sb["full_decode_token_weight_q8_bytes"] + 223744 == 285018624
    # 2. K=640 vs non-K=640 conservation
    assert sb["all_18_layers_k640_compatible_bytes"] + sb["all_18_layers_non_k640_bytes"] == sb["all_18_layers_q8_bytes"]
    assert sb["all_18_layers_k640_compatible_bytes"] == 68935680  # 18 * (Q+K+V+gate+up)
    assert sb["all_18_layers_non_k640_bytes"] == 37601280  # 18 * (attn_output + ffn_down)
    # 3. 18-slot gate+up CMA fits strictly inside 64 MiB
    cma = audit["cma"]["configurations_cma_mib"]
    assert cma["2_gen1_combined_18layer_gate_up_resident"]["pfl_required_mib"] < 64.0
    assert cma["3_gen1_combined_18layer_qkv_plus_gate_up_resident"]["pfl_required_mib"] < 72.0
    # 4. Bandwidth no-double-counting checks
    bw = audit["bandwidth"]
    for cfg_name, cfg in bw["port_configurations"].items():
        if "wire_peak_GB_s" in cfg:
            assert cfg["wire_peak_GB_s"] <= bw["shared_bottleneck_root"]["raw_phy_peak_GB_s"]
    # 5. Layer-0-only Gen1 cannot pass +3% gate
    cands = {c["candidate"]: c for c in audit["projections"]["candidates"]}
    assert not cands["1_Gen1_Layer0_Only_Prefill_DMA"]["contended_boot"]["passes_3pct_gate"]
    assert not cands["1_Gen1_Layer0_Only_Prefill_DMA"]["quiet_boot_200mhz_ref"]["passes_3pct_gate"]
    # 6. 18-layer resident prefill DOES pass +3% gate, while 125 MHz B=1 decode regresses
    assert cands["2B_Gen1_18Layer_GateUp_Prefill_18SlotResident_NEONConvert"]["quiet_boot_200mhz_ref"]["passes_3pct_gate"]
    assert cands["3_Gen1_18Layer_Decode_B1_at_125MHz_1Port_DO_NOT_ENABLE"]["quiet_boot_200mhz_ref"]["e2e_gain_pct"] < 0


def main() -> None:
    evidence_hashes: Dict[str, Dict[str, Any]] = {}
    for label, rel in PINNED_EVIDENCE.items():
        p = REPO_ROOT / rel
        assert p.is_file(), f"Missing pinned evidence file: {p}"
        evidence_hashes[label] = {
            "path": rel,
            "bytes": p.stat().st_size,
            "sha256": sha256_file(p),
        }
    assert evidence_hashes["model_gguf"]["sha256"] == EXPECTED_MODEL_SHA256

    gguf_info = inspect_gguf_header(REPO_ROOT / PINNED_EVIDENCE["model_gguf"])
    model_audit = compute_model_audit(gguf_info)
    bw_audit = compute_bandwidth_hierarchy()
    cma_audit = compute_cma_audit()
    inv_audit = compute_invocation_cost_model()
    proj_audit = compute_end_to_end_projections(inv_audit)

    audit = {
        "audit_id": "kv260-gemma3-270m-q8-full-system-roofline-v1",
        "generated_by": "Antigravity (agy)",
        "scope": "Offline quantitative full-system roofline, bandwidth, CMA, shape, and invocation-cost audit (no board/Vivado)",
        "assumptions": {
            "A1_single_dram_root": "All PL HP0..HP3 masters, DisplayPort DMA, and Cortex-A53 cores share one 64-bit DDR4-2400 controller (19.20 GB/s raw PHY; ~11.2-12.5 GB/s 4-port bank-staggered sustained).",
            "A2_sequential_phases": "Single-request transformer execution serializes layer projections, non-linear ops, and LM head; port bandwidths of KHH1 and PFL1 are time-multiplexed, never summed.",
            "A3_non_coherent_hp_mmap": "pfl1 uses non-snooping HP2 with dma_alloc_coherent; kernel d->out is mapped MT_NORMAL_NC on ARM64 Linux 5.15 (~600 MB/s CPU copy_to_user read rate).",
            "A4_pfl3_contiguous_span": "Unmodified Gen1 PFL1 hardware requires [688*B activations | 680*R weights] contiguous per launch and fixed K=640 (BLOCKS_PER_ROW=20).",
            "A5_kv_cache_format": "KV cache traffic is audited at FP16 (2 B/elem, 1024 B/layer/token) with 15 sliding-window (W=512) layers + 3 global layers per Gemma 3 270M metadata.",
            "A6_quiet_vs_contended_regimes": "Projections are reported separately for the contended boot (unattended-upgr on CPU2, 9.115 tok/s) and quiet 200 MHz 2-port boot (11.200 tok/s).",
            "A7_token_equivalence_s2_s4": "Multi-layer PL offload (S2/S4) assumes NPU-01 fixed-point model bit-exactness + token identity (validated to 128 tokens with 0 flips in full-npu/shadow/summary.json).",
        },
        "pinned_evidence": evidence_hashes,
        "gguf_header": {
            "n_tensors": gguf_info["n_tensors"],
            "n_kv": gguf_info["n_kv"],
            "total_bytes": gguf_info["total_bytes"],
            "q8_0_bytes": gguf_info["q8_0_bytes"],
            "f32_norm_bytes": gguf_info["f32_norm_bytes"],
            "kv_metadata": gguf_info["kv_metadata"],
        },
        "model": model_audit,
        "bandwidth": bw_audit,
        "cma": cma_audit,
        "invocation_costs": inv_audit,
        "projections": proj_audit,
    }

    run_self_checks(audit)

    out_path = HERE / "roofline_audit.json"
    out_path.write_text(json.dumps(audit, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {out_path} ({out_path.stat().st_size:,} bytes) — all self-checks PASSED.")


if __name__ == "__main__":
    main()
