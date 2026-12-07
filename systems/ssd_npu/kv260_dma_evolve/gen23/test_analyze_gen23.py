#!/usr/bin/env python3
"""Reproducible validation suite for analyze_gen23.py (offline, no board or Vivado access).

Exercises:
1. Real archived full-graph Mac QA Q40 traces (if present on disk) against installed
   independent_scores.c and local model.gguf.
2. Complete 32-case Gen2 (0/1/4/17 actual FFN layers) and 42-case Gen3 (QKV 0/18 x scalar/neon)
   synthetic positive cohorts explicitly labeled synthetic=true, verifying all 3,788,800 +
   10,311,680 = 14,100,480 signed Q40 outputs against real local GGUF weights.
3. Contended diagnostic cohort acceptance (quiet=false retained with removed=0, promotable=false).
4. Sixteen failing negative mutations recording structured counterexamples.
"""
from __future__ import annotations

import argparse
import contextlib
import ctypes
import hashlib
import io
import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
from typing import Any

import analyze_gen23 as ag


SYNTH_GEN_C = r"""
#include <stdint.h>
#include <math.h>

static double binary16(const uint8_t *p) {
    uint16_t h = (uint16_t)p[0] | ((uint16_t)p[1] << 8);
    unsigned e = (h >> 10) & 31, m = h & 1023;
    if (e == 31) return NAN;
    double x = e ? ldexp((double)(1024 + m), (int)e - 25) : ldexp((double)m, -24);
    return (h & 32768) ? -x : x;
}

void compute_rows(const uint8_t *act, const uint8_t *weights, int64_t *out, int b, int rows) {
    for (int r = 0; r < rows; r++) {
        const uint8_t *w0 = weights + 680 * r;
        for (int t = 0; t < b; t++) {
            const uint8_t *w = w0, *a = act + 680 * t;
            __int128 sum = 0;
            for (int k = 0; k < 20; k++, w += 34, a += 34) {
                int dot = 0;
                for (int i = 2; i < 34; i++) {
                    dot += (int)(int8_t)a[i] * (int)(int8_t)w[i];
                }
                double term = floor(ldexp((double)dot * binary16(a) * binary16(w), 40));
                sum += (int64_t)term;
            }
            out[b * r + t] = (int64_t)sum;
        }
    }
}
"""


def make_activation_bytes(positions: int, seed_tag: str) -> bytes:
    """Deterministic finite Q8_0 activation blocks (20 blocks x 34 bytes per position)."""
    buf = bytearray()
    # 0x3000 is binary16 0.125 (exact dyadic scale 2^-3).
    scale_le = struct.pack("<H", 0x3000)
    for pos in range(positions):
        for blk in range(20):
            digest = hashlib.sha256(f"{seed_tag}:{pos}:{blk}".encode()).digest()
            # Keep int8 values in [-31, 32] for realistic small activations.
            quants = bytes(((b & 63) - 31) & 0xFF for b in digest)
            buf.extend(scale_le)
            buf.extend(quants)
    assert len(buf) == positions * 680
    return bytes(buf)


def build_trace_cache(
    verifier: ag.OfflineQ40Verifier,
    tmp_dir: Path,
) -> dict[tuple[str, str, int], bytes]:
    """Precompute exact GGUF-backed Q40 binary trace payloads once per (prompt, group, layer)."""
    lib_path = tmp_dir / "synth_gen.so"
    c_file = tmp_dir / "synth_gen.c"
    c_file.write_text(SYNTH_GEN_C)
    subprocess.run(
        ["cc", "-O3", "-fno-fast-math", "-fPIC", "-shared", str(c_file), "-o", str(lib_path), "-lm"],
        check=True,
    )
    clib = ctypes.CDLL(str(lib_path))
    compute_rows = clib.compute_rows
    compute_rows.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    compute_rows.restype = None

    acts = {name: make_activation_bytes(n, f"synthetic-{name}") for name, n in ag.POSITIONS.items()}
    cache: dict[tuple[str, str, int], bytes] = {}
    for prompt, positions in ag.POSITIONS.items():
        act_all = acts[prompt]
        for (group, layer), tensors in verifier.weights.items():
            if group == "layer" and layer >= 17:
                continue
            rows = 4096 if group == "layer" else 1536
            magic = ag.PFL_TRACE_MAGIC if group == "layer" else ag.QKV_TRACE_MAGIC
            blob = bytearray()
            for first in range(0, positions, 8):
                b = min(8, positions - first)
                blob.extend(struct.pack("<4I", magic, first, b, rows))
                act_tile = act_all[first * 680 : (first + b) * 680]
                blob.extend(act_tile)
                for _tname, width, w_bytes in tensors:
                    out_arr = (ctypes.c_int64 * (b * width))()
                    compute_rows(act_tile, w_bytes, out_arr, b, width)
                    blob.extend(bytes(out_arr))
            cache[prompt, group, layer] = bytes(blob)
    return cache


def make_noise(quiet: bool = True) -> dict[str, Any]:
    if quiet:
        deltas = {"cpu0": (100, 97), "cpu1": (100, 98), "cpu2": (100, 97), "cpu3": (100, 99)}
    else:
        deltas = {"cpu0": (100, 88), "cpu1": (100, 70), "cpu2": (100, 82), "cpu3": (100, 96)}
    before = {k: [100000, 80000] for k in deltas}
    after = {k: [100000 + d[0], 80000 + d[1]] for k, d in deltas.items()}
    busy = {k: (d[0] - d[1]) / d[0] for k, d in deltas.items()}
    core02 = sum(busy[f"cpu{i}"] for i in range(3))
    qflag = core02 <= 0.15 and max(busy[f"cpu{i}"] for i in range(3)) <= 0.15
    return {
        "ticks_before": before,
        "ticks_after": after,
        "interval_s": 0.7512,
        "busy_fraction": busy,
        "busy_cores_0_2": core02,
        "quiet": qflag,
    }


def write_parent_envelope(parent_dir: Path, contended: bool = False) -> None:
    parent_dir.mkdir(parents=True, exist_ok=True)
    proc_line = "unattended-upgr R      0   1 31.2\n" if contended else "systemd         Ss     0   3  0.2\n"
    host_snap = (
        "Tue Dec  8 00:00:00 UTC 2026\n"
        "15000.00 40000.00\n"
        "0.12 0.10 0.09 1/320 12000\n"
        "/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq 1333333\n"
        "/sys/devices/system/cpu/cpu1/cpufreq/scaling_cur_freq 1333333\n"
        "/sys/devices/system/cpu/cpu2/cpufreq/scaling_cur_freq 1333333\n"
        "/sys/devices/system/cpu/cpu3/cpufreq/scaling_cur_freq 1333333\n"
        "/sys/class/hwmon/hwmon0/temp1_input 35100\n"
        "COMMAND         STAT  NI PSR %CPU\n"
        + proc_line
    )
    (parent_dir / "host-before.txt").write_text(host_snap)
    (parent_dir / "host-after.txt").write_text(host_snap)
    (parent_dir / "head-start.json").write_text('{"status":0,"pending":0,"quiescent":1,"pl0_ref_hz":99999999}\n')
    (parent_dir / "head-end.json").write_text('{"status":2,"pending":0,"quiescent":1,"pl0_ref_hz":99999999}\n')
    (parent_dir / "prefill-start.json").write_text(
        '{"device_id":1346784305,"pl0_ref_hz":99999999,"buffer_bytes":67108864,"status":0,"pending":0,"quiescent":1}\n'
    )
    (parent_dir / "prefill-end.json").write_text(
        '{"device_id":1346784305,"pl0_ref_hz":99999999,"buffer_bytes":67108864,"status":2,"pending":0,"quiescent":1}\n'
    )
    (parent_dir / "head-transport.jsonl").write_text(
        '{"mode":0,"bytes0":8192,"bytes1":0,"xor0":3767074335,"xor1":0,"cycles":618,"driver_ns":77571}\n'
        '{"mode":1,"bytes0":4096,"bytes1":4096,"xor0":3767296905,"xor1":302486,"cycles":303,"driver_ns":35680}\n'
    )
    (parent_dir / "head-fixtures.jsonl").write_text(
        '{"case":0,"ioctl_errno":0,"status":2,"cycles":451,"rows_per_port":8,"driver_wall_ns":86030,'
        '"ports":[{"bytes":6128,"rows":8,"beats":383,"flags":0,"mask":15,"match":true},'
        '{"bytes":6128,"rows":8,"beats":383,"flags":0,"mask":15,"match":true}],'
        '"top_ids":[2,4,10,11],"expected_top_ids":[2,4,10,11],"pass":true}\n'
        '{"case":1,"ioctl_errno":0,"status":2,"cycles":516,"rows_per_port":8,"driver_wall_ns":31451,'
        '"ports":[{"bytes":6128,"rows":8,"beats":383,"flags":0,"mask":15,"match":true},'
        '{"bytes":6128,"rows":8,"beats":383,"flags":0,"mask":15,"match":true}],'
        '"top_ids":[9,11,1,4],"expected_top_ids":[9,11,1,4],"pass":true}\n'
    )
    (parent_dir / "prefill-fixture-sha256.txt").write_text(
        "signed_b1.i64le: OK\nsigned_b1.input: OK\nsigned_b3.i64le: OK\nsigned_b3.input: OK\n"
        "source.json: OK\nstorage_layer0_b8.i64le: OK\nstorage_layer0_b8.input: OK\n"
    )
    (parent_dir / "prefill-fixtures.jsonl").write_text(
        '{"fixture":"signed_b1","rows":5,"batch":1,"gold_scores":5,"mmio_words":10,"dma_write_bytes":40,"b_responses":1,"dma_pio_words":0,"match":true}\n'
        '{"fixture":"signed_b3","rows":4,"batch":3,"gold_scores":12,"mmio_words":24,"dma_write_bytes":96,"b_responses":1,"dma_pio_words":0,"match":true}\n'
        '{"fixture":"storage_layer0_b8","rows":5,"batch":8,"gold_scores":40,"mmio_words":80,"dma_write_bytes":320,"b_responses":2,"dma_pio_words":0,"match":true}\n'
    )


def render_stderr_and_events(
    positions: int,
    output_ids: list[int],
    actual_ffn: int,
    qkv_layers: int,
    qualify: bool,
    converter: str | None,
) -> tuple[str, dict[str, Any]]:
    lines = [
        "GEMMA_POOL_WORKER tid=20001 main=1 cpus=2",
        "GEMMA_POOL_WORKER tid=20002 main=0 cpus=0",
        "GEMMA_POOL_WORKER tid=20003 main=0 cpus=1",
        "GEMMA_POOL mode=pinned members=3 poll=0 checked=3",
    ]
    for layer in range(max(actual_ffn, qkv_layers)):
        if layer < qkv_layers:
            assert converter is not None
            for first in range(0, positions, 8):
                b = min(8, positions - first)
                payload = 1536 * b * 8
                stage_ns = 960000 if first == 0 else 0
                quant_ns = 32000 if first == 0 else 0
                conv_ns = (85000 if converter == "neon" else 420000) * b
                cycles = 65280 + 43 * b + 12000
                lines.append(
                    f"QKV_LAUNCH layer={layer} backend=physical first={first} batch={b} rows=1536 "
                    f"bytes={1044480 + 688 * b} cycles={cycles} flags=0 write_bytes={payload} "
                    f"b_responses={payload // 256} stage_ns={stage_ns} ioctl_ns=1350000 "
                    f"quant_ns={quant_ns} convert_ns={conv_ns} converter={converter}"
                )
            lines.append(f"QKV_APPLY layer={layer} role=q positions={positions} rows=1024 native_skipped=1 pending=6")
            lines.append(f"QKV_APPLY layer={layer} role=k positions={positions} rows=256 native_skipped=1 pending=4")
            lines.append(f"QKV_APPLY layer={layer} role=v positions={positions} rows=256 native_skipped=1 pending=0")

        if layer < actual_ffn:
            for first in range(0, positions, 8):
                b = min(8, positions - first)
                payload = 4096 * b * 8
                init_ns = 250000 if (layer == 0 and first == 0) else 0
                stage_ns = 2500000 if first == 0 else 0
                pack_ns = 6000
                input_prep_ns = init_ns + stage_ns + pack_ns + 4000
                input_cpu_ns = input_prep_ns - 500
                device_ns = 1780000
                return_ns = 3000
                out_copy_ns = 260000 * b
                kernel_ns = device_ns + return_ns + out_copy_ns + 8000
                ioctl_ns = kernel_ns + 15000
                submit_ns = input_prep_ns + ioctl_ns + 9000
                quant_ns = 36000 if first == 0 else 0
                audit_ns = (4500000 * b) if qualify else 0
                conv_ns = (190000 if converter == "neon" else 950000) * b
                cycles = 174080 + 43 * b + 46000
                checked = 4096 * b if qualify else 0
                lines.append(
                    f"PFL_RETURN layer={layer} transport=dma first={first} batch={b} write_bytes={payload} "
                    f"b_responses={payload // 256} write_fault=0 pio_words=0 out_copy_ns={out_copy_ns} "
                    f"init_ns={init_ns} input_prep_ns={input_prep_ns} input_cpu_ns={input_cpu_ns}"
                )
                conv_suffix = f" converter={converter}" if converter is not None else ""
                lines.append(
                    f"PFL_LAUNCH layer={layer} backend=physical first={first} batch={b} rows=4096 "
                    f"outputs={4096 * b} cycles={cycles} bytes={2785280 + 688 * b} act_beats={43 * b} "
                    f"weight_beats=174080 result_bytes={payload} result_words=0 flags=0 checked={checked} "
                    f"stage_ns={stage_ns} pack_ns={pack_ns} device_ns={device_ns} return_ns={return_ns} "
                    f"kernel_ns={kernel_ns} ioctl_ns={ioctl_ns} submit_ns={submit_ns} "
                    f"quant_ns={quant_ns} audit_ns={audit_ns} convert_ns={conv_ns}{conv_suffix}"
                )
            gate_wall = 8000000 * ((positions + 7) // 8)
            lines.append(
                f"PFL_APPLY layer={layer} role=gate positions={positions} native_skipped=1 "
                f"returned={2048 * positions} act_stride=2560 dst_stride=8192 same_pair=0"
            )
            lines.append(f"PFL_ROLE_TIME layer={layer} role=gate positions={positions} wall_ns={gate_wall} publish_ns=45000")
            lines.append(
                f"PFL_APPLY layer={layer} role=up positions={positions} native_skipped=1 "
                f"returned={2048 * positions} act_stride=2560 dst_stride=8192 same_pair=1"
            )
            lines.append(f"PFL_ROLE_TIME layer={layer} role=up positions={positions} wall_ns=82000 publish_ns=48000")

    tokens_17 = [184, *output_ids]
    phases_17 = ["warmup", "prefill", *(["decode"] * 15)]
    for phase, tok in zip(phases_17, tokens_17):
        alt = (tok + 1) % 262144
        lines.append(
            f"KHH_DECISION phase={phase} first={tok} second={alt} "
            f"lead_q40=28000000000000 runner_q40=20000000000000 radius_q40=2500000000 token={tok}"
        )
    for phase, calls in ag.HEAD_PHASES:
        lines.append(f"KHH_HOOK phase={phase} calls={calls} certified={calls} fallback=0 checked=0 errors=0")
    lines.append(
        "KHH_STAGE unique_weight_bytes=178257920 layout_bytes=178259296 allocated_bytes=184549376 "
        "staging_ns=280000000 weight_xor0=7c26c18a weight_xor1=011d2cfd"
    )
    for phase, calls in ag.HEAD_PHASES:
        lines.append(
            f"KHH_DMA phase={phase} calls={calls} bytes={178259296 * calls} rows={262144 * calls} "
            f"macs={167772160 * calls} ops={335544320 * calls} cycles={5600000 * calls} "
            f"ioctl_ns={28000000 * calls} driver_ns={27950000 * calls} flagged_calls=0"
        )
    raw = "\n".join(lines) + "\n"
    parsed = {
        "workers": ag.parse_log_events(raw, "GEMMA_POOL_WORKER"),
        "pfl_launch": ag.parse_log_events(raw, "PFL_LAUNCH"),
        "pfl_return": ag.parse_log_events(raw, "PFL_RETURN"),
        "pfl_apply": ag.parse_log_events(raw, "PFL_APPLY"),
        "pfl_roles": ag.parse_log_events(raw, "PFL_ROLE_TIME"),
        "qkv_launch": ag.parse_log_events(raw, "QKV_LAUNCH"),
        "head_dma": ag.parse_log_events(raw, "KHH_DMA"),
        "head_hooks": ag.parse_log_events(raw, "KHH_HOOK"),
        "head_token_decisions": ag.parse_log_events(raw, "KHH_DECISION"),
    }
    return raw, parsed


def generate_synthetic_gen2(
    base_dir: Path,
    oracles: dict[str, Any],
    trace_cache: dict[tuple[str, str, int], bytes],
    quiet: bool = True,
) -> Path:
    write_parent_envelope(base_dir, contended=not quiet)
    model_dir = base_dir / "model"
    model_dir.mkdir(parents=True, exist_ok=True)

    sw = {f"synthetic/{k}": v for k, v in ag.GEN2_SOFTWARE_DIGESTS.items()}
    manifest = {
        "synthetic": True,
        "synthetic_note": "Offline deterministic validation fixture; not a physical KV260 capture.",
        "begin": "2026-12-08T00:00:00+00:00",
        "end": "2026-12-08T00:08:00+00:00",
        "firmware_sha256": ag.FIRMWARE_SHA256,
        "model_sha256": ag.MODEL_SHA256,
        "cpu_khz": "1333333",
        "software": sw,
        "plan": [list(x) for x in ag.gen2_schedule()],
        "scope": "synthetic validation of Gen2 0/1/4/17 actual FFN layer sweep",
    }
    (model_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")

    runs_lines: list[str] = []
    for idx, (prompt, depth, rnd, audit) in enumerate(ag.gen2_schedule()):
        tag = ag.gen2_label(prompt, depth, rnd, audit)
        actual_ffn = ag.GEN2_REQUESTED_TO_ACTUAL_FFN[depth]
        positions = ag.POSITIONS[prompt]
        resp = oracles[prompt]["response"]
        ctx = resp["context"]
        prompt_ids = [2, *ctx[:-16]]
        output_ids = ctx[-16:]
        delivered_hex = resp["response"].encode().hex()

        # Synthetic prefill/elapsed model: each offloaded FFN layer saves slightly on large storage batch
        # after cold staging, while decode tail stays constant ~1.11s (13.5 tok/s).
        base_prefill = {"short": 0.255, "storage": 1.025, "holdout": 0.690}[prompt]
        delta_per_layer = {"short": 0.0005, "storage": -0.0045, "holdout": -0.0020}[prompt]
        prefill_s = round(base_prefill + actual_ffn * delta_per_layer + (0.040 if audit else 0.0) + rnd * 0.0002, 6)
        ttft_s = round(prefill_s + 0.0007, 6)
        elapsed_s = round(ttft_s + 1.1110, 6)

        client_json = {
            "threads": 3,
            "prompt_ids": prompt_ids,
            "output_ids": output_ids,
            "delivered_hex": delivered_hex,
            "eog": False,
            "prefill_s": prefill_s,
            "ttft_s": ttft_s,
            "elapsed_s": elapsed_s,
        }
        (model_dir / f"{tag}.json").write_text(json.dumps(client_json) + "\n")
        raw_stderr, parsed = render_stderr_and_events(
            positions=positions,
            output_ids=output_ids,
            actual_ffn=actual_ffn,
            qkv_layers=0,
            qualify=audit,
            converter=None,
        )
        (model_dir / f"{tag}.stderr").write_text(raw_stderr)

        trace_entries: list[dict[str, Any]] = []
        if audit:
            for layer in range(actual_ffn):
                tpath = model_dir / f"{tag}.trace.layer{layer:02d}"
                payload = trace_cache[prompt, "layer", layer]
                tpath.write_bytes(payload)
                trace_entries.append(
                    {
                        "layer": layer,
                        "gate": f"blk.{layer}.ffn_gate.weight",
                        "up": f"blk.{layer}.ffn_up.weight",
                        "file": tpath.name,
                        "sha256": hashlib.sha256(payload).hexdigest(),
                        "positions": positions,
                        "signed_q40_values": 4096 * positions,
                    }
                )

        rec = {
            **client_json,
            "arm": f"L{depth}",
            "requested_layers": depth,
            "prompt": prompt,
            "round": rnd,
            "verified": audit,
            "exact": True,
            "started_at": f"2026-12-08T00:{idx // 6:02d}:{(idx % 6) * 10:02d}+00:00",
            "finished_at": f"2026-12-08T00:{idx // 6:02d}:{(idx % 6) * 10 + 5:02d}+00:00",
            "host_before": make_noise(quiet=quiet),
            "pool": "pinned",
            "poll": 0,
            "workers": parsed["workers"],
            "trace_files": trace_entries,
            "actual_layers": list(range(actual_ffn)),
            "q40_shadow_outputs": (4096 * positions * actual_ffn) if audit else 0,
            "pfl_launch": parsed["pfl_launch"],
            "pfl_return": parsed["pfl_return"],
            "pfl_apply": parsed["pfl_apply"],
            "pfl_roles": parsed["pfl_roles"],
            "head_dma": parsed["head_dma"],
            "head_hooks": parsed["head_hooks"],
            "head_token_decisions": parsed["head_token_decisions"],
        }
        runs_lines.append(json.dumps(rec))

    (model_dir / "runs.jsonl").write_text("\n".join(runs_lines) + "\n")
    return model_dir


def generate_synthetic_gen3(
    base_dir: Path,
    oracles: dict[str, Any],
    trace_cache: dict[tuple[str, str, int], bytes],
    quiet: bool = True,
) -> Path:
    write_parent_envelope(base_dir, contended=not quiet)
    model_dir = base_dir / "model"
    model_dir.mkdir(parents=True, exist_ok=True)

    manifest = {
        "synthetic": True,
        "synthetic_note": "Offline deterministic validation fixture; not a physical KV260 capture.",
        "source": ag.GEN3_SOURCE_COMMIT,
        "begin": "2026-12-08T00:10:00+00:00",
        "end": "2026-12-08T00:22:00+00:00",
        "program_sha256": ag.GEN3_PROGRAM_SHA256,
        "inputs": {f"/synthetic/{k}": v for k, v in ag.GEN3_INPUT_DIGESTS.items()},
        "common_software": {f"/synthetic/{k}": v for k, v in ag.GEN3_COMMON_DIGESTS.items()},
        "oracles": ag.ORACLE_DIGESTS,
        "timed_rounds": 4,
        "oracle_replay_pending": False,
    }
    (model_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")

    runs_lines: list[str] = []
    for idx, (rnd, prompt, qkv, converter, qualify) in enumerate(ag.gen3_schedule()):
        tag = ag.gen3_label(rnd, prompt, qkv, converter, qualify)
        positions = ag.POSITIONS[prompt]
        resp = oracles[prompt]["response"]
        ctx = resp["context"]
        prompt_ids = [2, *ctx[:-16]]
        output_ids = ctx[-16:]
        delivered_hex = resp["response"].encode().hex()

        base_prefill = {"short": 0.262, "storage": 0.955, "holdout": 0.660}[prompt]
        qkv_delta = ({"short": 0.008, "storage": -0.035, "holdout": -0.015}[prompt]) if qkv == 18 else 0.0
        neon_delta = ({"short": -0.008, "storage": -0.042, "holdout": -0.025}[prompt]) if converter == "neon" else 0.0
        prefill_s = round(base_prefill + qkv_delta + neon_delta + (0.060 if qualify else 0.0) + rnd * 0.0002, 6)
        ttft_s = round(prefill_s + 0.0007, 6)
        elapsed_s = round(ttft_s + 1.1110, 6)

        client_json = {
            "threads": 3,
            "prompt_ids": prompt_ids,
            "output_ids": output_ids,
            "delivered_hex": delivered_hex,
            "eog": False,
            "prefill_s": prefill_s,
            "ttft_s": ttft_s,
            "elapsed_s": elapsed_s,
        }
        stdout_path = model_dir / f"{tag}.json"
        stderr_path = model_dir / f"{tag}.stderr"
        stdout_path.write_text(json.dumps(client_json) + "\n")

        raw_stderr, parsed = render_stderr_and_events(
            positions=positions,
            output_ids=output_ids,
            actual_ffn=17,
            qkv_layers=qkv,
            qualify=qualify,
            converter=converter,
        )
        stderr_path.write_text(raw_stderr)

        if qualify:
            for layer in range(17):
                (model_dir / f"{tag}.trace.layer{layer:02d}").write_bytes(trace_cache[prompt, "layer", layer])
            for layer in range(qkv):
                (model_dir / f"{tag}.trace.qkv{layer:02d}").write_bytes(trace_cache[prompt, "qkv", layer])

        counts = {
            "PFL": {
                "tiles": len(parsed["pfl_launch"]),
                "signed_outputs": 17 * positions * 4096,
                "cycles": sum(v["cycles"] for v in parsed["pfl_launch"]),
                "ioctl_ns": sum(v["ioctl_ns"] for v in parsed["pfl_launch"]),
                "convert_ns": sum(v["convert_ns"] for v in parsed["pfl_launch"]),
            },
            "QKV": {
                "tiles": len(parsed["qkv_launch"]),
                "signed_outputs": qkv * positions * 1536,
                "cycles": sum(v["cycles"] for v in parsed["qkv_launch"]),
                "ioctl_ns": sum(v["ioctl_ns"] for v in parsed["qkv_launch"]),
                "convert_ns": sum(v["convert_ns"] for v in parsed["qkv_launch"]),
            },
        }
        rec = {
            **client_json,
            "arm": f"q{qkv}-{converter}",
            "round": rnd,
            "prompt": prompt,
            "qkv_layers": qkv,
            "converter": converter,
            "qualify": qualify,
            "host_before": make_noise(quiet=quiet),
            "started_at": f"2026-12-08T00:{10 + idx // 6:02d}:{(idx % 6) * 10:02d}+00:00",
            "finished_at": f"2026-12-08T00:{10 + idx // 6:02d}:{(idx % 6) * 10 + 5:02d}+00:00",
            "stderr_sha256": ag.sha256_file(stderr_path),
            "stdout_sha256": ag.sha256_file(stdout_path),
            "counts": counts,
        }
        runs_lines.append(json.dumps(rec))

    (model_dir / "runs.jsonl").write_text("\n".join(runs_lines) + "\n")
    return model_dir


def verify_archived_mac_qa_traces(repo_root: Path, verifier: ag.OfflineQ40Verifier) -> dict[str, Any]:
    """Verify real archived full-graph Mac QA traces on disk if present."""
    results: dict[str, Any] = {}
    gen2_qa = repo_root / "build/kv260-gemma-dma-evolve/gen2-qa"
    if gen2_qa.is_dir() and (gen2_qa / "short-18.trace.layer00").is_file():
        gen2_src = repo_root / "build/kv260-gemma-dma-evolve/gen2/experiments/kv260-pfl1-prefill-layers"
        gen2_verifier = ag.OfflineQ40Verifier(
            gguf_path=verifier.gguf_path,
            oracle_source_dir=gen2_src if gen2_src.is_dir() else verifier.c_path.parent,
            need_qkv=False,
        )
        tmp_g2 = tempfile.mkdtemp(prefix="qa-gen2-trace-check-")
        try:
            tmp_path = Path(tmp_g2)
            for stem in ("short-4", "short-18", "storage-4", "storage-18"):
                for p in gen2_qa.glob(f"{stem}.trace.*"):
                    (tmp_path / p.name).symlink_to(p)
            rep = gen2_verifier.verify_traces(
                model_dir=tmp_path,
                jobs=[
                    {"label": "short-4", "positions": 6, "groups": [("layer", 4, 4096, ag.PFL_TRACE_MAGIC)]},
                    {"label": "short-18", "positions": 6, "groups": [("layer", 17, 4096, ag.PFL_TRACE_MAGIC)]},
                    {"label": "storage-4", "positions": 28, "groups": [("layer", 4, 4096, ag.PFL_TRACE_MAGIC)]},
                    {"label": "storage-18", "positions": 28, "groups": [("layer", 17, 4096, ag.PFL_TRACE_MAGIC)]},
                ],
            )
            results["gen2_mac_qa_real_traces_via_check_tile"] = {
                "directory": str(gen2_qa),
                "independent_scores_sha256": rep["independent_scores_sha256"],
                "trace_file_count": rep["trace_file_count"],
                "signed_q40_checked": rep["signed_q40_checked"],
                "pass": True,
            }
        finally:
            shutil.rmtree(tmp_g2)

    dual_neon = repo_root / "build/kv260-gemma-dma-evolve/gen3-qkv/build/dual-mac-neon"
    if dual_neon.is_dir() and (dual_neon / "short-18-18.trace.layer00").is_file():
        tmp_check = tempfile.mkdtemp(prefix="qa-trace-check-")
        try:
            tmp_path = Path(tmp_check)
            for p in dual_neon.glob("short-18-18.trace.*"):
                (tmp_path / p.name).symlink_to(p)
            for p in dual_neon.glob("storage-18-18.trace.*"):
                (tmp_path / p.name).symlink_to(p)
            rep = verifier.verify_traces(
                model_dir=tmp_path,
                jobs=[
                    {
                        "label": "short-18-18",
                        "positions": 6,
                        "groups": [("layer", 17, 4096, ag.PFL_TRACE_MAGIC), ("qkv", 18, 1536, ag.QKV_TRACE_MAGIC)],
                    },
                    {
                        "label": "storage-18-18",
                        "positions": 28,
                        "groups": [("layer", 17, 4096, ag.PFL_TRACE_MAGIC), ("qkv", 18, 1536, ag.QKV_TRACE_MAGIC)],
                    },
                ],
            )
            results["gen3_dual_mac_neon_real_traces"] = {
                "directory": str(dual_neon),
                "trace_file_count": rep["trace_file_count"],
                "signed_q40_checked": rep["signed_q40_checked"],
                "pass": True,
            }
        finally:
            shutil.rmtree(tmp_check)
    return results


def run_cli_quiet(argv: list[str]) -> int:
    buf_out, buf_err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(buf_out), contextlib.redirect_stderr(buf_err):
        return ag.main(argv)


def expect_rejection(
    name: str,
    argv: list[str],
    expected_stage: str,
    tmp_dir: Path,
) -> dict[str, Any]:
    fail_file = tmp_dir / f"{name}.failure.json"
    rc = run_cli_quiet([*argv, "--failure-out", str(fail_file)])
    assert rc == 1, f"Negative test {name} unexpectedly exited with {rc}"
    receipt = json.loads(fail_file.read_text())
    assert receipt["status"] == "rejected", receipt
    assert receipt["stage"] == expected_stage, f"{name}: expected stage {expected_stage}, got {receipt}"
    if isinstance(receipt.get("target"), str) and receipt["target"].startswith(str(tmp_dir)):
        receipt["target"] = "<tmpdir>" + receipt["target"][len(str(tmp_dir)) :]
    return {"case": name, "expected_stage": expected_stage, "exit_code": rc, "receipt": receipt}


def clone_capture(src_model_dir: Path, dst_base: Path) -> Path:
    dst_base.mkdir(parents=True, exist_ok=True)
    for item in src_model_dir.parent.iterdir():
        if item.name == "model":
            continue
        shutil.copy2(item, dst_base / item.name)
    dst_model = dst_base / "model"
    dst_model.mkdir()
    for item in src_model_dir.iterdir():
        if ".trace." in item.name:
            (dst_model / item.name).symlink_to(item)
        else:
            shutil.copy2(item, dst_model / item.name)
    return dst_model


def run_suite(write_report: Path | None = None) -> dict[str, Any]:
    worktree_root = ag.find_worktree_root()
    repo_root = ag.find_repo_root(worktree_root)
    gguf_path = repo_root / "build/kv260-gemma-board/build/local/model.gguf"
    oracle_src = repo_root / "build/kv260-gemma-dma-evolve/gen3-qkv/experiments/kv260-pfl1-prefill-layers"
    ollama_path = worktree_root / "systems/ssd_npu/gemma_board/evidence/ollama.json"
    holdout_path = worktree_root / "systems/ssd_npu/kv260_max_campaign/evidence/replay/holdout.json"
    baseline_path = worktree_root / "systems/ssd_npu/kv260_dma_evolve/baseline/runs.jsonl"

    oracles = ag.load_signed_oracles(ollama_path, holdout_path)
    verifier = ag.OfflineQ40Verifier(gguf_path=gguf_path, oracle_source_dir=oracle_src, need_qkv=True)

    with tempfile.TemporaryDirectory(prefix="gen23-validation-") as tmp_str:
        tmp = Path(tmp_str)
        real_qa = verify_archived_mac_qa_traces(repo_root, verifier)
        trace_cache = build_trace_cache(verifier, tmp)

        gen2_pos = generate_synthetic_gen2(tmp / "pos_gen2", oracles, trace_cache, quiet=True)
        gen3_pos = generate_synthetic_gen3(tmp / "pos_gen3", oracles, trace_cache, quiet=True)

        gen2_out = tmp / "gen2_summary.json"
        gen3_out = tmp / "gen3_summary.json"
        both_out = tmp / "both_summary.json"

        assert run_cli_quiet(["gen2", str(gen2_pos), "--allow-synthetic", "--out", str(gen2_out)]) == 0
        assert run_cli_quiet(["gen3", str(gen3_pos), "--gen2", str(gen2_pos), "--allow-synthetic", "--out", str(gen3_out)]) == 0
        assert run_cli_quiet(["both", str(gen2_pos), str(gen3_pos), "--allow-synthetic", "--out", str(both_out)]) == 0

        rep_g2 = json.loads(gen2_out.read_text())
        rep_g3 = json.loads(gen3_out.read_text())
        rep_both = json.loads(both_out.read_text())

        assert rep_g2["synthetic"] is True and rep_g2["evidence_class"] == "synthetic" and rep_g2["promotable"] is False
        assert [rep_g2["arms"][a]["actual_ffn_layers"] for a in ("L0", "L1", "L4", "L18")] == [0, 1, 4, 17]
        assert rep_g2["qualification_and_offline_q40_audit"]["offline_trace_verification"]["signed_q40_checked"]["layer"] == 3788800
        assert rep_g2["holdout"]["excluded_from_primary_score"] is True
        assert set(rep_g2["holdout"]["arms"]) == {"L0", "L1", "L4", "L18"}

        assert rep_g3["synthetic"] is True and rep_g3["evidence_class"] == "synthetic" and rep_g3["promotable"] is False
        assert rep_g3["qualification_and_offline_q40_audit"]["offline_trace_verification"]["signed_q40_checked"] == {
            "layer": 7380992,
            "qkv": 2930688,
        }
        assert "paired_queue_gen2_cross_check" in rep_g3["native_reference"]
        assert rep_both["gen2"]["runs_jsonl_sha256"] == rep_g2["runs_jsonl_sha256"]
        assert rep_both["gen3"]["runs_jsonl_sha256"] == rep_g3["runs_jsonl_sha256"]

        # Contended diagnostic cohort check (valid structure, noisy host -> accepted with cohort_quiet=False, removed=0)
        gen2_noisy = generate_synthetic_gen2(tmp / "noisy_gen2", oracles, trace_cache, quiet=False)
        noisy_out = tmp / "noisy_gen2_summary.json"
        assert run_cli_quiet(["gen2", str(gen2_noisy), "--allow-synthetic", "--out", str(noisy_out)]) == 0
        rep_noisy = json.loads(noisy_out.read_text())
        assert rep_noisy["noise"]["cohort_quiet"] is False and rep_noisy["noise"]["removed"] == 0

        negatives: list[dict[str, Any]] = []

        # 1 & 2. Default physical mode rejects synthetic manifests
        negatives.append(expect_rejection("gen2_synthetic_rejected_default_mode", ["gen2", str(gen2_pos)], "manifest", tmp))
        negatives.append(expect_rejection("gen3_synthetic_rejected_default_mode", ["gen3", str(gen3_pos)], "manifest", tmp))

        # 3. Gen2 schedule swap
        m = clone_capture(gen2_pos, tmp / "neg_g2_sched")
        lines = (m / "runs.jsonl").read_text().splitlines()
        lines[5], lines[6] = lines[6], lines[5]
        (m / "runs.jsonl").write_text("\n".join(lines) + "\n")
        negatives.append(expect_rejection("gen2_schedule_order_swap", ["gen2", str(m), "--allow-synthetic"], "schedule", tmp))

        # 4. Gen2 illegal 18th FFN layer (layer 17 executed)
        m = clone_capture(gen2_pos, tmp / "neg_g2_layer17")
        rows = [json.loads(s) for s in (m / "runs.jsonl").read_text().splitlines()]
        rows[1]["actual_layers"] = list(range(18))
        (m / "runs.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
        negatives.append(
            expect_rejection("gen2_illegal_18th_ffn_layer", ["gen2", str(m), "--allow-synthetic"], "actual_layers", tmp)
        )

        # 5. Gen2 token ID divergence
        m = clone_capture(gen2_pos, tmp / "neg_g2_tok")
        rows = [json.loads(s) for s in (m / "runs.jsonl").read_text().splitlines()]
        rows[4]["output_ids"][0] ^= 1
        (m / "runs.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
        negatives.append(
            expect_rejection("gen2_output_token_mismatch", ["gen2", str(m), "--allow-synthetic"], "application_oracle", tmp)
        )

        # 6. Gen3 delivered bytes divergence
        m = clone_capture(gen3_pos, tmp / "neg_g3_bytes")
        rows = [json.loads(s) for s in (m / "runs.jsonl").read_text().splitlines()]
        bad_hex = "ff" + rows[10]["delivered_hex"][2:]
        rows[10]["delivered_hex"] = bad_hex
        (m / "runs.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
        negatives.append(
            expect_rejection("gen3_delivered_bytes_mismatch", ["gen3", str(m), "--allow-synthetic"], "application_oracle", tmp)
        )

        # 7. Gen2 1-LSB signed Q40 score corruption (with updated trace SHA-256 so only independent_scores.c catches it)
        m = clone_capture(gen2_pos, tmp / "neg_g2_q40")
        tfile = m / "0-short-L4-qualify.trace.layer02"
        data = bytearray(tfile.read_bytes())
        tfile.unlink()
        score_offset = 16 + 6 * 680 + (6 * 13 + 4) * 8  # row 13, token 4 in gate
        data[score_offset] ^= 1
        tfile.write_bytes(data)
        rows = [json.loads(s) for s in (m / "runs.jsonl").read_text().splitlines()]
        rows[0]["trace_files"][2]["sha256"] = hashlib.sha256(data).hexdigest()
        (m / "runs.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
        negatives.append(
            expect_rejection("gen2_q40_1lsb_arithmetic_mismatch", ["gen2", str(m), "--allow-synthetic"], "q40_trace_arithmetic", tmp)
        )

        # 8. Gen3 QKV 1-LSB signed Q40 score corruption
        m = clone_capture(gen3_pos, tmp / "neg_g3_qkv_q40")
        tfile = m / "0-short-q18-neon-qualify.trace.qkv11"
        data = bytearray(tfile.read_bytes())
        tfile.unlink()
        # Inside attn_k (after header + 6*680 act + 6*1024*8 attn_q), row 7, token 2
        score_offset = 16 + 6 * 680 + 6 * 1024 * 8 + (6 * 7 + 2) * 8
        data[score_offset] ^= 1
        tfile.write_bytes(data)
        negatives.append(
            expect_rejection("gen3_qkv_q40_1lsb_arithmetic_mismatch", ["gen3", str(m), "--allow-synthetic"], "q40_trace_arithmetic", tmp)
        )

        # 9. Gen2 trace SHA-256 mismatch vs runs.jsonl receipt
        m = clone_capture(gen2_pos, tmp / "neg_g2_tracesha")
        tfile = m / "0-short-L4-qualify.trace.layer00"
        tfile.unlink()
        tfile.write_bytes(trace_cache["short", "layer", 1])
        negatives.append(
            expect_rejection("gen2_trace_sha256_mismatch", ["gen2", str(m), "--allow-synthetic"], "trace_sha256", tmp)
        )

        # 10. Gen3 raw stderr SHA-256 tamper
        m = clone_capture(gen3_pos, tmp / "neg_g3_stderrsha")
        ef = m / "1-short-q0-scalar.stderr"
        ef.write_text(ef.read_text() + "# tampered\n")
        negatives.append(
            expect_rejection("gen3_stderr_sha256_mismatch", ["gen3", str(m), "--allow-synthetic"], "raw_receipt_sha256", tmp)
        )

        # 11. Gen2 missing cold weight staging on first==0
        m = clone_capture(gen2_pos, tmp / "neg_g2_nostage")
        sf = m / "1-short-L1.stderr"
        sf.write_text(sf.read_text().replace("stage_ns=2500000", "stage_ns=0", 1))
        rows = [json.loads(s) for s in (m / "runs.jsonl").read_text().splitlines()]
        for r in rows:
            if r["round"] == 1 and r["prompt"] == "short" and r["arm"] == "L1":
                r["pfl_launch"][0]["stage_ns"] = 0
        (m / "runs.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
        negatives.append(
            expect_rejection("gen2_missing_cold_staging_tile0", ["gen2", str(m), "--allow-synthetic"], "cold_staging", tmp)
        )

        # 12. Gen3 duplicate tail-tile weight staging (first==8 on 28-position storage)
        m = clone_capture(gen3_pos, tmp / "neg_g3_tailstage")
        tag = "1-storage-q18-neon"
        sf = m / f"{tag}.stderr"
        sf.write_text(sf.read_text().replace("first=8 batch=8 rows=1536 bytes=1049984 cycles=65624 flags=0", "UNCHANGED"))
        # Replace first QKV_LAUNCH with first=8 stage_ns=0 -> stage_ns=40000
        old_text = (m / f"{tag}.stderr").read_text()
        target = "QKV_LAUNCH layer=0 backend=physical first=8 batch=8 rows=1536 bytes=1049984 cycles=77624 flags=0 write_bytes=98304 b_responses=384 stage_ns=0"
        replaced = target.replace("stage_ns=0", "stage_ns=40000")
        assert target in old_text
        sf.write_text(old_text.replace(target, replaced, 1))
        new_sha = ag.sha256_file(sf)
        rows = [json.loads(s) for s in (m / "runs.jsonl").read_text().splitlines()]
        for r in rows:
            if ag.gen3_label(r["round"], r["prompt"], r["qkv_layers"], r["converter"], r["qualify"]) == tag:
                r["stderr_sha256"] = new_sha
        (m / "runs.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
        negatives.append(
            expect_rejection("gen3_duplicate_tail_tile_staging", ["gen3", str(m), "--allow-synthetic"], "cold_staging", tmp)
        )

        # 13. Gen3 converter mismatch (scalar emitted inside neon arm)
        m = clone_capture(gen3_pos, tmp / "neg_g3_conv")
        tag = "1-short-q18-neon"
        sf = m / f"{tag}.stderr"
        sf.write_text(sf.read_text().replace("converter=neon", "converter=scalar", 1))
        new_sha = ag.sha256_file(sf)
        rows = [json.loads(s) for s in (m / "runs.jsonl").read_text().splitlines()]
        for r in rows:
            if ag.gen3_label(r["round"], r["prompt"], r["qkv_layers"], r["converter"], r["qualify"]) == tag:
                r["stderr_sha256"] = new_sha
        (m / "runs.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
        negatives.append(
            expect_rejection("gen3_converter_mismatch", ["gen3", str(m), "--allow-synthetic"], "qkv", tmp)
        )

        # 14. Gen2 TTFT < prefill_s timing boundary violation
        m = clone_capture(gen2_pos, tmp / "neg_g2_ttft")
        jf = m / "1-short-L0.json"
        jdoc = json.loads(jf.read_text())
        jdoc["ttft_s"] = jdoc["prefill_s"] - 0.001
        jf.write_text(json.dumps(jdoc) + "\n")
        rows = [json.loads(s) for s in (m / "runs.jsonl").read_text().splitlines()]
        rows[4]["ttft_s"] = jdoc["ttft_s"]
        (m / "runs.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
        negatives.append(
            expect_rejection("gen2_ttft_below_prefill", ["gen2", str(m), "--allow-synthetic"], "timing_boundary", tmp)
        )

        # 15. Gen3 noise flag falsification (quiet=True when busy > 0.15)
        m = clone_capture(gen3_pos, tmp / "neg_g3_noise")
        rows = [json.loads(s) for s in (m / "runs.jsonl").read_text().splitlines()]
        noisy_win = make_noise(quiet=False)
        noisy_win["quiet"] = True
        rows[8]["host_before"] = noisy_win
        (m / "runs.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
        negatives.append(
            expect_rejection("gen3_noise_quiet_falsification", ["gen3", str(m), "--allow-synthetic"], "noise", tmp)
        )

        # 16. Gen2 KHH1 Q40 certificate separation failure (lead - runner == 2 * radius, violating strict >)
        m = clone_capture(gen2_pos, tmp / "neg_g2_khhcert")
        tag = "1-short-L0"
        sf = m / f"{tag}.stderr"
        sf.write_text(
            sf.read_text().replace(
                "lead_q40=28000000000000 runner_q40=20000000000000 radius_q40=2500000000",
                "lead_q40=20005000000000 runner_q40=20000000000000 radius_q40=2500000000",
                1,
            )
        )
        rows = [json.loads(s) for s in (m / "runs.jsonl").read_text().splitlines()]
        rows[4]["head_token_decisions"][0]["lead_q40"] = 20005000000000
        (m / "runs.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
        negatives.append(
            expect_rejection("gen2_khh1_certificate_margin_violation", ["gen2", str(m), "--allow-synthetic"], "khh1_head", tmp)
        )

        summary = {
            "schema": "kv260-gen23-checker-validation-v1",
            "offline_only": True,
            "board_or_vivado_used": False,
            "pinned_artifacts_verified": {
                "gguf_sha256": ag.sha256_file(gguf_path),
                "independent_scores_c_sha256": ag.sha256_file(oracle_src / "independent_scores.c"),
                "weights_json_sha256": ag.sha256_file(oracle_src / "weights.json"),
                "qkv_weights_json_sha256": ag.sha256_file(oracle_src / "qkv_weights.json"),
                "ollama_json_sha256": ag.sha256_file(ollama_path),
                "holdout_json_sha256": ag.sha256_file(holdout_path),
                "baseline_runs_sha256": ag.sha256_file(baseline_path),
            },
            "archived_real_host_trace_checks": real_qa,
            "synthetic_positive_cohorts": {
                "gen2_ffn_0_1_4_17": {
                    "synthetic": rep_g2["synthetic"],
                    "evidence_class": rep_g2["evidence_class"],
                    "promotable": rep_g2["promotable"],
                    "receipt_count": rep_g2["receipt_count"],
                    "timed_count": rep_g2["timed_count"],
                    "actual_executed_ffn_layers": rep_g2["layer_sweep_contract"]["actual_executed_ffn_layers"],
                    "trace_file_count": rep_g2["qualification_and_offline_q40_audit"]["offline_trace_verification"][
                        "trace_file_count"
                    ],
                    "signed_q40_checked": rep_g2["qualification_and_offline_q40_audit"]["offline_trace_verification"][
                        "signed_q40_checked"
                    ],
                    "median_app_tps_by_arm": {a: rep_g2["arms"][a]["median_app_tps"] for a in ag.GEN2_ARMS},
                    "median_tail_tps_by_arm": {a: rep_g2["arms"][a]["median_tail_tps"] for a in ag.GEN2_ARMS},
                    "median_pair_ttft_s_by_arm": {a: rep_g2["arms"][a]["median_pair_ttft_s"] for a in ag.GEN2_ARMS},
                    "median_pair_cold_stage_ms_by_arm": rep_g2["cold_staging"]["median_pair_body_cold_stage_ms_by_arm"],
                },
                "gen3_qkv_0_18_x_converter": {
                    "synthetic": rep_g3["synthetic"],
                    "evidence_class": rep_g3["evidence_class"],
                    "promotable": rep_g3["promotable"],
                    "receipt_count": rep_g3["receipt_count"],
                    "timed_count": rep_g3["timed_count"],
                    "trace_file_count": rep_g3["qualification_and_offline_q40_audit"]["offline_trace_verification"][
                        "trace_file_count"
                    ],
                    "signed_q40_checked": rep_g3["qualification_and_offline_q40_audit"]["offline_trace_verification"][
                        "signed_q40_checked"
                    ],
                    "median_app_tps_by_arm": {a: rep_g3["arms"][a]["median_app_tps"] for a in ag.GEN3_ARMS},
                    "median_tail_tps_by_arm": {a: rep_g3["arms"][a]["median_tail_tps"] for a in ag.GEN3_ARMS},
                    "median_pair_ttft_s_by_arm": {a: rep_g3["arms"][a]["median_pair_ttft_s"] for a in ag.GEN3_ARMS},
                    "median_pair_cold_stage_ms_by_arm": rep_g3["cold_staging"]["median_pair_body_cold_stage_ms_by_arm"],
                    "in_cohort_full_native_body_present": rep_g3["native_reference"][
                        "in_cohort_full_native_body_present"
                    ],
                },
                "gen2_contended_diagnostic": {
                    "synthetic": rep_noisy["synthetic"],
                    "cohort_quiet": rep_noisy["noise"]["cohort_quiet"],
                    "removed": rep_noisy["noise"]["removed"],
                    "promotable": rep_noisy["promotable"],
                },
            },
            "recorded_runner_gaps_closed_by_checker": [
                "gen2_trial.py labels requested depth 18 as L18 while Gemma block 17 gathers 1 logit position before FFN, so only 17 actual FFN pairs (layers 0..16) execute; checker enforces actual_layers == 0/1/4/17 and rejects any layer-17 FFN event.",
                "gen2_trial.py checked Q40 trace headers on-board without offline independent_scores.c + GGUF tensor verification, KHH1 2*radius_q40 certificate margin, GEMMA_POOL pinned=3/poll=0, single-port cycle lower bounds, or cold-staging/nested-time boundaries; checker enforces all of them offline.",
                "gen3_trial.py fixes PFL_LAYERS=18 (17 actual FFN layers) across all four arms and has no in-cohort FFN=0,QKV=0 full-native-body control; checker separates within-cohort factorial contrasts (vs q0-scalar/q0-neon) from full-native-body references (prior accepted baseline and same-queue Gen2 L0) and blocks standalone native-body promotion claims unless native-body reference gates are satisfied.",
                "gen3_trial.py --audit omitted cold-staging verification (first==0 stage_ns>0, tail first>0 stage_ns==0), single-port cycle lower bounds, nested PFL timing intervals, and host_before 0.75s CPU noise validation; checker enforces all of them.",
            ],
            "negative_counterexamples_count": len(negatives),
            "negative_counterexamples": negatives,
        }

        if write_report is not None:
            write_report.parent.mkdir(parents=True, exist_ok=True)
            write_report.write_text(json.dumps(summary, indent=2, allow_nan=False) + "\n")
        return summary


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--write-report", type=Path, default=None, help="Write JSON validation report to path")
    args = ap.parse_args()
    summary = run_suite(write_report=args.write_report)
    print(
        json.dumps(
            {
                "status": "ok",
                "archived_real_host_trace_checks": summary["archived_real_host_trace_checks"],
                "gen2_synthetic_q40_checked": summary["synthetic_positive_cohorts"]["gen2_ffn_0_1_4_17"][
                    "signed_q40_checked"
                ],
                "gen3_synthetic_q40_checked": summary["synthetic_positive_cohorts"]["gen3_qkv_0_18_x_converter"][
                    "signed_q40_checked"
                ],
                "negative_counterexamples_count": summary["negative_counterexamples_count"],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
