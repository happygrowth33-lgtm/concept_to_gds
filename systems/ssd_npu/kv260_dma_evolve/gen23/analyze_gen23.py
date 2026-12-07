#!/usr/bin/env python3
"""Deterministic offline checker and summary for KV260 Gen2 and Gen3 fixed experiments.

Validates incoming physical captures at:
  - build/kv260-gemma-dma-evolve/board/gen2/model  (0/1/4/17 actual FFN layer sweep)
  - build/kv260-gemma-dma-evolve/board/gen3/model  (QKV 0/18 x scalar/neon converter sweep)

No KV260 board access, SSH, or Vivado invocation is performed. Invalid or incomplete
inputs exit 1 with a structured counterexample receipt.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import ctypes
import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
from statistics import mean, median, stdev
import struct
import subprocess
import sys
import tempfile
from typing import Any


MODEL_SHA256 = "e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881"
FIRMWARE_SHA256 = "c9ccc8b79b0b3742171b1d6745ca460d2f2b8b1ae3fd74325c573ef0caab9420"
BASELINE_RUNS_SHA256 = "c061ee9da771d5d2f600c38f38512ea4eb5897d0f0ae0b7513de770926c94940"

ORACLE_DIGESTS = {
    "ollama.json": "7b613736c5a13d3abbb8983e87661b55bb9f404a45558d3c5c19fea908593957",
    "holdout.json": "9d7d80868ab35f613b1b18cc8c60abf6de61f40c37f6ca6ed209fe8ac6992ecd",
}

# Canonical SHA-256 of json.dumps([prompt_ids, output_ids, delivered_hex], separators=(",", ":"))
GOLD_CANONICAL_SHA256 = {
    "short": "f63860a98d2bf3d80260a9a8d27d24c091192a78d0c0261aca76b03ab0124568",
    "storage": "5ad5baa4e4d842e7637e499e96e9a335ec66462f7af615b86d759eb3a20eee7e",
    "holdout": "e97d394d116cf849d62d7993a8fa4f7e025197cf52fbd2d5f8a7a01d96bec1cf",
}

INDEPENDENT_SCORES_SHA256_GEN3 = "191271d5d28f73edffc0271e194f5836ab549ac1f52ac13a6fcde4389355974d"
INDEPENDENT_SCORES_SHA256_GEN2 = "0145e4e55aa1931e68286d1f459192929cea21948042785d33282f29e436b5e8"
FFN_WEIGHTS_JSON_SHA256 = "5cc755a590d4da185eb45f4c2e472fdd0162b3982d1ccf13caed905c94a631b3"
QKV_WEIGHTS_JSON_SHA256 = "aa524786a233b946736b1efc29c99af257e2a40e307af5b41d58e8cde840c465"

GEN2_SOFTWARE_DIGESTS = {
    "model.gguf": MODEL_SHA256,
    "affinity_client": "0a0e6fbe4c6392491b3c685a2ee746e34ef88f0bea3e5a28a19d73dc58387772",
    "libkhh_user.so": "04bbe9a4ca1841b6e24dba07bfcd3a6ff2760a33a18cad0f98bb99653507ad3c",
    "libggml-cpu.so": "878d02f553401e85b44e6b13c01b2c4428f4f172a946d1c0c41080d1b890974f",
    "libllama.so": "0c89a99e75e31be4bd275fa659b16531d85ffb43834f5b223ec7dc2ca6167e21",
    "libpfl_project.so": "df95832fde3813bab9f1c7219cddb5c12a25fdb490ad9f87c5deaa54b26a3fd3",
    "libggml-base.so": "fb052f040b8576ab2b48dc71d804416041a0d366918baf6f073ebfcbb4f6ea1f",
    "libggml.so": "0758b3beb6eb627fafd8c0c188c54d3e14b268355480f4c7b36e057e7cb27130",
    "ollama.json": ORACLE_DIGESTS["ollama.json"],
    "holdout.json": ORACLE_DIGESTS["holdout.json"],
    "pfl1.ko": "958904ab6c5c0381d487107a26dd580681123c4da90063a4b3dbabb2bf1215cf",
    "khh.ko": "269ccb2192f2d1bebca1cde446bacfe26301bb642b84f2fb010671ddd7190567",
    "check_transport": "a757893f37b5a16dea63905851267064868caa4e1cb6e30d8840d81cf12daf5c",
    "gen2_trial.py": "855331377911291e75e9ded226e36363f13a0240e64a1be3e5dca35338a48365",
    "noise.py": "e27ca5a28f91629440893544a655a8da1bea08222ccb916b3ff4dd28b25798f8",
}

GEN3_SOURCE_COMMIT = "241c722aff7c36df6baec5e341cd80a3c33f8e46"
GEN3_PROGRAM_SHA256 = "6339146f2539739a9dc8efd522e4acf41e9c7765d20159f39d63140e59179844"
GEN3_INPUT_DIGESTS = {
    "libggml-cpu.so": "615b92685fc966d2cb362a09fa9461d0ac5e6518d2a220adc40b171fa1833190",
    "libllama.so": "f14f6a4f972a3fb527d7e677bfda17ed6ac447fbb169df98918c19a2bd603eca",
    "libpfl_project.so": "dac92b0dfdca27a12d793b6c47e88c46a6790a6e5d92d3a172730b63706f36d2",
    "model.gguf": MODEL_SHA256,
    "affinity_client": "0a0e6fbe4c6392491b3c685a2ee746e34ef88f0bea3e5a28a19d73dc58387772",
    "libkhh_user.so": "04bbe9a4ca1841b6e24dba07bfcd3a6ff2760a33a18cad0f98bb99653507ad3c",
    "gen3.tgz": "7d49c660341e9144ffa4f9abd6b23a41a773a2710a27e63990061534ace891a1",
    "kv260-head-prefill-dma.bit.bin": FIRMWARE_SHA256,
    "libggml-base.so": "fb052f040b8576ab2b48dc71d804416041a0d366918baf6f073ebfcbb4f6ea1f",
    "libggml.so": "0758b3beb6eb627fafd8c0c188c54d3e14b268355480f4c7b36e057e7cb27130",
}
GEN3_COMMON_DIGESTS = {
    "check_transport": "a757893f37b5a16dea63905851267064868caa4e1cb6e30d8840d81cf12daf5c",
    "pfl1.ko": "958904ab6c5c0381d487107a26dd580681123c4da90063a4b3dbabb2bf1215cf",
    "khh.ko": "269ccb2192f2d1bebca1cde446bacfe26301bb642b84f2fb010671ddd7190567",
    "noise.py": "e27ca5a28f91629440893544a655a8da1bea08222ccb916b3ff4dd28b25798f8",
}

POSITIONS = {"short": 6, "storage": 28, "holdout": 19}
HEAD_PHASES = (("warmup", 1), ("prefill", 1), ("decode", 15))
PFL_TRACE_MAGIC = 0x314C4650
QKV_TRACE_MAGIC = 0x33564B51

GEN2_REQUESTED_TO_ACTUAL_FFN = {0: 0, 1: 1, 4: 4, 18: 17}
GEN2_ARMS = ("L0", "L1", "L4", "L18")
GEN3_ARMS_TUPLE = ((0, "scalar"), (18, "scalar"), (0, "neon"), (18, "neon"))
GEN3_ARMS = tuple(f"q{qkv}-{conv}" for qkv, conv in GEN3_ARMS_TUPLE)
GEN3_WILLIAMS_ORDERS = ((0, 1, 3, 2), (1, 2, 0, 3), (2, 3, 1, 0), (3, 0, 2, 1))

PARENT_ENVELOPE_FILES = (
    "host-before.txt",
    "host-after.txt",
    "head-start.json",
    "head-end.json",
    "prefill-start.json",
    "prefill-end.json",
    "head-transport.jsonl",
    "head-fixtures.jsonl",
    "prefill-fixture-sha256.txt",
    "prefill-fixtures.jsonl",
)


class CohortRejection(ValueError):
    """Structured fail-closed rejection with a deterministic counterexample payload."""

    def __init__(self, stage: str, message: str, **counterexample: Any) -> None:
        super().__init__(message)
        self.stage = stage
        self.counterexample = counterexample

    def to_dict(self, generation: str, target: str) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "status": "rejected",
            "generation": generation,
            "target": target,
            "stage": self.stage,
            "reason": str(self),
        }
        if self.counterexample:
            payload["counterexample"] = self.counterexample
        return payload


def reject(condition: bool, stage: str, message: str, **counterexample: Any) -> None:
    if not condition:
        raise CohortRejection(stage, message, **counterexample)


def sha256_file(path: Path) -> str:
    reject(path.is_file(), "io", f"missing required file {path}", path=str(path))
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def find_worktree_root() -> Path:
    return Path(__file__).resolve().parents[4]


def find_repo_root(worktree_root: Path) -> Path:
    dot_git = worktree_root / ".git"
    if dot_git.is_dir():
        return worktree_root
    if dot_git.is_file():
        text = dot_git.read_text().strip()
        if text.startswith("gitdir:"):
            gitdir = Path(text.split(":", 1)[1].strip())
            if not gitdir.is_absolute():
                gitdir = (worktree_root / gitdir).resolve()
            if gitdir.parent.name == "worktrees" and gitdir.parent.parent.name == ".git":
                return gitdir.parent.parent.parent
    return worktree_root


def gen2_schedule() -> list[tuple[str, int, int, bool]]:
    out: list[tuple[str, int, int, bool]] = [("short", 4, 0, True)]
    for name in ("short", "storage", "holdout"):
        out.append((name, 18, 0, True))
    orders = [
        (0, 1, 18, 4),
        (4, 18, 1, 0),
        (1, 4, 0, 18),
        (18, 0, 4, 1),
        (4, 18, 1, 0),
        (0, 1, 18, 4),
    ]
    for k, order in enumerate(orders):
        prompt = ("short", "storage")[k % 2]
        rnd = 1 + k // 2
        for depth in order:
            out.append((prompt, depth, rnd, False))
    for depth in (0, 4, 18, 1):
        out.append(("holdout", depth, 0, False))
    return out


def gen2_label(prompt: str, depth: int, rnd: int, audit: bool) -> str:
    return f"{rnd}-{prompt}-L{depth}" + ("-qualify" if audit else "")


def gen3_schedule() -> list[tuple[int, str, int, str, bool]]:
    out: list[tuple[int, str, int, str, bool]] = []
    for name in ("short", "storage", "holdout"):
        for converter in ("scalar", "neon"):
            out.append((0, name, 18, converter, True))
    for rnd in range(1, 5):
        for i, name in enumerate(("short", "storage")):
            for code in GEN3_WILLIAMS_ORDERS[(rnd - 1 + 2 * i) % 4]:
                qkv, converter = GEN3_ARMS_TUPLE[code]
                out.append((rnd, name, qkv, converter, False))
    for qkv, converter in GEN3_ARMS_TUPLE:
        out.append((0, "holdout", qkv, converter, False))
    return out


def gen3_label(rnd: int, prompt: str, qkv: int, converter: str, qualify: bool) -> str:
    return f"{rnd}-{prompt}-q{qkv}-{converter}" + ("-qualify" if qualify else "")


def parse_log_events(raw: str, tag: str) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    prefix = tag + " "
    for lineno, line in enumerate(raw.splitlines(), 1):
        if line.startswith(prefix):
            item: dict[str, Any] = {}
            for part in line.split()[1:]:
                reject("=" in part, "stderr_parse", f"malformed {tag} field on line {lineno}", field=part)
                key, value = part.split("=", 1)
                reject(key not in item, "stderr_parse", f"duplicate field {key} in {tag}", line=lineno, key=key)
                item[key] = int(value) if re.fullmatch(r"-?\d+", value) else value
            records.append(item)
    return records


def load_signed_oracles(ollama_path: Path, holdout_path: Path) -> dict[str, Any]:
    obs_ollama = sha256_file(ollama_path)
    reject(
        obs_ollama == ORACLE_DIGESTS["ollama.json"],
        "oracle_pin",
        "ollama.json SHA-256 mismatch",
        path=str(ollama_path),
        expected=ORACLE_DIGESTS["ollama.json"],
        observed=obs_ollama,
    )
    obs_holdout = sha256_file(holdout_path)
    reject(
        obs_holdout == ORACLE_DIGESTS["holdout.json"],
        "oracle_pin",
        "holdout.json SHA-256 mismatch",
        path=str(holdout_path),
        expected=ORACLE_DIGESTS["holdout.json"],
        observed=obs_holdout,
    )
    prompts = json.loads(ollama_path.read_text())["prompts"]
    oracles = {
        "short": prompts["short"],
        "storage": prompts["storage"],
        "holdout": json.loads(holdout_path.read_text()),
    }
    for name, entry in oracles.items():
        resp = entry["response"]
        ctx = resp["context"]
        canonical = [
            [2, *ctx[:-16]],
            ctx[-16:],
            resp["response"].encode().hex(),
        ]
        digest = hashlib.sha256(json.dumps(canonical, separators=(",", ":")).encode()).hexdigest()
        reject(
            digest == GOLD_CANONICAL_SHA256[name],
            "oracle_pin",
            f"loaded oracle {name} disagrees with frozen GOLD canonical SHA-256",
            prompt=name,
            expected=GOLD_CANONICAL_SHA256[name],
            observed=digest,
        )
    return oracles


def load_baseline_reference(baseline_runs_path: Path) -> dict[str, Any]:
    obs = sha256_file(baseline_runs_path)
    reject(
        obs == BASELINE_RUNS_SHA256,
        "baseline_pin",
        "baseline/runs.jsonl SHA-256 mismatch",
        path=str(baseline_runs_path),
        expected=BASELINE_RUNS_SHA256,
        observed=obs,
    )
    rows = [json.loads(line) for line in baseline_runs_path.read_text().splitlines() if line.strip()]
    head_timed: dict[tuple[int, str], dict[str, Any]] = {}
    head_holdout: dict[str, Any] | None = None
    for row in rows:
        if row["arm"] != "head":
            continue
        if row["round"] == 0 and row["prompt"] == "holdout":
            head_holdout = row
        elif row["round"] in (1, 2, 3) and row["prompt"] in ("short", "storage"):
            head_timed[row["round"], row["prompt"]] = row
    rounds = []
    for rnd in (1, 2, 3):
        s = head_timed[rnd, "short"]
        g = head_timed[rnd, "storage"]
        rounds.append(
            {
                "round": rnd,
                "app_tps": 32.0 / (s["elapsed_s"] + g["elapsed_s"]),
                "tail_tps": 30.0 / ((s["elapsed_s"] - s["ttft_s"]) + (g["elapsed_s"] - g["ttft_s"])),
                "pair_ttft_s": s["ttft_s"] + g["ttft_s"],
                "short_ttft_s": s["ttft_s"],
                "storage_ttft_s": g["ttft_s"],
            }
        )
    out: dict[str, Any] = {
        "source": str(baseline_runs_path),
        "raw_sha256": obs,
        "round_count": 3,
        "rounds": rounds,
        "median_app_tps": median(x["app_tps"] for x in rounds),
        "median_tail_tps": median(x["tail_tps"] for x in rounds),
        "median_pair_ttft_s": median(x["pair_ttft_s"] for x in rounds),
        "median_short_ttft_s": median(x["short_ttft_s"] for x in rounds),
        "median_storage_ttft_s": median(x["storage_ttft_s"] for x in rounds),
    }
    if head_holdout is not None:
        out["holdout"] = request_timing_metrics(head_holdout)
    return out


def check_noise_window(noise: Any, context: dict[str, Any]) -> dict[str, Any]:
    reject(isinstance(noise, dict), "noise", "missing host_before noise dictionary", **context)
    for key in ("interval_s", "ticks_before", "ticks_after", "busy_fraction", "busy_cores_0_2", "quiet"):
        reject(key in noise, "noise", f"missing noise field {key}", field=key, **context)
    interval = noise["interval_s"]
    reject(
        isinstance(interval, (int, float)) and not isinstance(interval, bool) and interval >= 0.75,
        "noise",
        "noise sampling interval below 0.75s",
        observed_interval_s=interval,
        **context,
    )
    fractions: list[float] = []
    for cpu in ("cpu0", "cpu1", "cpu2"):
        reject(
            cpu in noise["ticks_before"] and cpu in noise["ticks_after"] and cpu in noise["busy_fraction"],
            "noise",
            f"missing {cpu} in host_before ticks",
            cpu=cpu,
            **context,
        )
        before = noise["ticks_before"][cpu]
        after = noise["ticks_after"][cpu]
        reject(
            isinstance(before, list) and isinstance(after, list) and len(before) == 2 and len(after) == 2,
            "noise",
            f"malformed tick pair for {cpu}",
            cpu=cpu,
            **context,
        )
        total = after[0] - before[0]
        idle = after[1] - before[1]
        reject(
            isinstance(total, int) and isinstance(idle, int) and 0 <= idle <= total and total > 0,
            "noise",
            f"invalid CPU tick delta on {cpu}",
            cpu=cpu,
            total_delta=total,
            idle_delta=idle,
            **context,
        )
        frac = (total - idle) / total
        fractions.append(frac)
        reject(
            math.isclose(frac, noise["busy_fraction"][cpu], rel_tol=1e-9, abs_tol=1e-12),
            "noise",
            f"busy_fraction disagrees with raw ticks on {cpu}",
            cpu=cpu,
            expected=frac,
            observed=noise["busy_fraction"][cpu],
            **context,
        )
    total_busy = sum(fractions)
    reject(
        math.isclose(total_busy, noise["busy_cores_0_2"], rel_tol=1e-9, abs_tol=1e-12),
        "noise",
        "busy_cores_0_2 disagrees with sum of cpu0..cpu2 busy fractions",
        expected=total_busy,
        observed=noise["busy_cores_0_2"],
        **context,
    )
    expected_quiet = total_busy <= 0.15 and max(fractions) <= 0.15
    reject(
        type(noise["quiet"]) is bool and noise["quiet"] is expected_quiet,
        "noise",
        "quiet boolean disagrees with 0.15 core-equivalent / 15% per-core contract",
        expected_quiet=expected_quiet,
        observed_quiet=noise["quiet"],
        busy_cores_0_2=total_busy,
        max_core_busy=max(fractions),
        **context,
    )
    return {
        "quiet": expected_quiet,
        "interval_s": interval,
        "busy_cores_0_2": total_busy,
        "max_core_0_2": max(fractions),
    }


def check_token_and_timing_oracle(
    record: dict[str, Any],
    prompt: str,
    oracles: dict[str, Any],
    context: dict[str, Any],
) -> None:
    expected = oracles[prompt]["response"]
    n = POSITIONS[prompt]
    for field in ("prompt_ids", "output_ids", "delivered_hex", "eog", "threads", "prefill_s", "ttft_s", "elapsed_s"):
        reject(field in record, "application_oracle", f"missing application field {field}", field=field, **context)
    prompt_ids = record["prompt_ids"]
    output_ids = record["output_ids"]
    delivered_hex = record["delivered_hex"]
    canonical = hashlib.sha256(
        json.dumps([prompt_ids, output_ids, delivered_hex], separators=(",", ":")).encode()
    ).hexdigest()
    reject(
        len(prompt_ids) == expected["prompt_eval_count"] == n
        and prompt_ids[0] == 2
        and prompt_ids[1:] + output_ids == expected["context"]
        and expected["eval_count"] == len(output_ids) == 16
        and expected["done_reason"] == "length"
        and delivered_hex == expected["response"].encode().hex()
        and canonical == GOLD_CANONICAL_SHA256[prompt],
        "application_oracle",
        "prompt IDs, 16 output IDs, or delivered bytes diverge from frozen oracle",
        expected_canonical_sha256=GOLD_CANONICAL_SHA256[prompt],
        observed_canonical_sha256=canonical,
        expected_output_ids=expected["context"][-16:],
        observed_output_ids=output_ids,
        **context,
    )
    reject(
        record["eog"] is False and record["threads"] == 3,
        "application_oracle",
        "unexpected EOG or thread count",
        eog=record["eog"],
        threads=record["threads"],
        **context,
    )
    prefill_s = record["prefill_s"]
    ttft_s = record["ttft_s"]
    elapsed_s = record["elapsed_s"]
    reject(
        all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in (prefill_s, ttft_s, elapsed_s))
        and 0 < prefill_s <= ttft_s < elapsed_s,
        "timing_boundary",
        "invalid timing boundary (require 0 < prefill_s <= ttft_s < elapsed_s < inf)",
        prefill_s=prefill_s,
        ttft_s=ttft_s,
        elapsed_s=elapsed_s,
        **context,
    )


def check_khh1_head(
    dma_rows: list[dict[str, Any]],
    hook_rows: list[dict[str, Any]],
    decisions: list[dict[str, Any]],
    output_ids: list[int],
    context: dict[str, Any],
) -> dict[str, int]:
    expected_phases = [p for p, _ in HEAD_PHASES]
    reject(
        [r.get("phase") for r in dma_rows] == expected_phases
        and [r.get("phase") for r in hook_rows] == expected_phases,
        "khh1_head",
        "KHH1 summary phase sequence mismatch",
        observed_dma_phases=[r.get("phase") for r in dma_rows],
        observed_hook_phases=[r.get("phase") for r in hook_rows],
        **context,
    )
    for d, h, (phase, calls) in zip(dma_rows, hook_rows, HEAD_PHASES):
        reject(
            d.get("calls") == h.get("calls") == h.get("certified") == calls
            and h.get("fallback") == 0
            and h.get("errors") == 0
            and d.get("rows") == 262144 * calls
            and d.get("bytes") == 178259296 * calls
            and isinstance(d.get("cycles"), int)
            and d["cycles"] >= calls
            and d.get("flagged_calls", 0) == 0,
            "khh1_head",
            f"invalid KHH1 coverage, fallback, or flagged call in phase {phase}",
            phase=phase,
            dma=d,
            hook=h,
            **context,
        )
    expected_schedule = [p for p, count in HEAD_PHASES for _ in range(count)]
    reject(
        [c.get("phase") for c in decisions] == expected_schedule
        and [c.get("token") for c in decisions[1:]] == output_ids,
        "khh1_head",
        "KHH1 per-token decision schedule or output token IDs mismatch",
        observed_tokens=[c.get("token") for c in decisions[1:]],
        expected_tokens=output_ids,
        **context,
    )
    for idx, c in enumerate(decisions):
        first = c.get("first")
        second = c.get("second")
        token = c.get("token")
        lead = c.get("lead_q40")
        runner = c.get("runner_q40")
        radius = c.get("radius_q40")
        reject(
            all(isinstance(v, int) for v in (first, second, token, lead, runner, radius))
            and 0 <= first == token < 262144
            and 0 <= second < 262144
            and first != second
            and radius >= 0
            and lead - runner > 2 * radius,
            "khh1_head",
            f"KHH1 Q40 certificate separation failed at decision {idx}",
            decision_index=idx,
            decision=c,
            **context,
        )
    return {
        "certified_calls": sum(h["certified"] for h in hook_rows),
        "head_bytes": sum(d["bytes"] for d in dma_rows),
        "head_cycles": sum(d["cycles"] for d in dma_rows),
    }


def read_nonneg_ints(item: dict[str, Any], fields: str, stage: str, context: dict[str, Any]) -> dict[str, int]:
    out: dict[str, int] = {}
    for key in fields.split():
        val = item.get(key)
        reject(type(val) is int and val >= 0, stage, f"invalid integer counter {key}", field=key, value=val, **context)
        out[key] = val
    return out


def check_pfl_ffn_events(
    launches: list[dict[str, Any]],
    returns: list[dict[str, Any]],
    applies: list[dict[str, Any]],
    role_times: list[dict[str, Any]],
    actual_layers: int,
    positions: int,
    qualify: bool,
    expected_converter: str | None,
    context: dict[str, Any],
) -> dict[str, Any]:
    if actual_layers == 0:
        reject(
            not any((launches, returns, applies, role_times)),
            "pfl_ffn",
            "unexpected PFL FFN events when actual_ffn_layers == 0",
            launches=len(launches),
            returns=len(returns),
            applies=len(applies),
            role_times=len(role_times),
            **context,
        )
        return {
            "actual_ffn_layers": 0,
            "physical": {
                "launches": 0,
                "bytes": 0,
                "result_bytes": 0,
                "write_bytes": 0,
                "b_responses": 0,
                "pio_words": 0,
                "write_fault": 0,
                "cycles": 0,
                "outputs": 0,
                "checked": 0,
            },
            "nonoverlap_wall_ns": {
                "stage_ns": 0,
                "quant_ns": 0,
                "audit_ns": 0,
                "convert_ns": 0,
                "pack_ns": 0,
                "init_ns": 0,
                "device_ns": 0,
                "return_ns": 0,
                "out_copy_ns": 0,
                "prep_other_ns": 0,
                "kernel_other_ns": 0,
                "ioctl_other_ns": 0,
                "submit_other_ns": 0,
                "publish_ns": 0,
            },
            "inclusive_and_cpu_ns": {
                "submit_ns": 0,
                "ioctl_ns": 0,
                "kernel_ns": 0,
                "input_prep_ns": 0,
                "input_cpu_ns": 0,
                "gate_wall_ns": 0,
                "up_wall_ns": 0,
            },
            "cold_staged_layers": 0,
        }

    reject(
        0 < actual_layers <= 17,
        "pfl_ffn",
        "actual_ffn_layers must be within 1..17 (layer 17 gathers 1 position before FFN)",
        actual_ffn_layers=actual_layers,
        **context,
    )
    expected_tiles = [
        (layer, first, min(8, positions - first))
        for layer in range(actual_layers)
        for first in range(0, positions, 8)
    ]
    obs_launch_tiles = [(x.get("layer"), x.get("first"), x.get("batch")) for x in launches]
    obs_return_tiles = [(x.get("layer"), x.get("first"), x.get("batch")) for x in returns]
    reject(
        obs_launch_tiles == expected_tiles and obs_return_tiles == expected_tiles,
        "pfl_ffn",
        "missing, extra, or out-of-order PFL FFN tile launch/return sequence",
        expected_tiles=expected_tiles,
        observed_launch_tiles=obs_launch_tiles,
        observed_return_tiles=obs_return_tiles,
        **context,
    )

    counters: Counter[str] = Counter()
    exclusive: Counter[str] = Counter()
    envelopes: Counter[str] = Counter()
    cold_staged_layers = 0

    for (layer, first, b), x, r in zip(expected_tiles, launches, returns):
        results = 4096 * b
        payload = results * 8
        tile_ctx = {**context, "pfl_layer": layer, "tile_first": first, "batch": b}
        reject(
            x.get("backend") == "physical"
            and (x.get("rows"), x.get("outputs"), x.get("checked"), x.get("flags"))
            == (4096, results, results if qualify else 0, 0),
            "pfl_ffn",
            "PFL FFN backend, geometry, flags, or shadow check count mismatch",
            launch=x,
            **tile_ctx,
        )
        if expected_converter is not None:
            reject(
                x.get("converter") == expected_converter,
                "pfl_ffn",
                "PFL FFN converter mismatch",
                expected_converter=expected_converter,
                observed_converter=x.get("converter"),
                **tile_ctx,
            )
        reject(
            (x.get("bytes"), x.get("act_beats"), x.get("weight_beats"), x.get("result_bytes"), x.get("result_words"))
            == (2785280 + 688 * b, 43 * b, 174080, payload, 0),
            "pfl_ffn",
            "PFL FFN byte/beat accounting mismatch",
            launch=x,
            **tile_ctx,
        )
        reject(
            r.get("transport") == "dma"
            and r.get("write_bytes") == payload
            and r.get("pio_words") == 0
            and r.get("write_fault") == 0
            and isinstance(r.get("b_responses"), int)
            and payload // 256 <= r["b_responses"] <= payload // 16,
            "pfl_ffn",
            "PFL FFN DMA return receipt or AXI B-response mismatch",
            ret=r,
            **tile_ctx,
        )
        c_launch = read_nonneg_ints(x, "bytes result_bytes cycles outputs checked", "pfl_ffn", tile_ctx)
        c_ret = read_nonneg_ints(r, "write_bytes b_responses pio_words write_fault", "pfl_ffn", tile_ctx)
        reject(
            c_launch["cycles"] >= 43 * b + 174080,
            "pfl_ffn",
            "impossible single-port AXI read cycle count on PFL FFN",
            observed_cycles=c_launch["cycles"],
            min_cycles=43 * b + 174080,
            **tile_ctx,
        )
        t_vals = read_nonneg_ints(
            x,
            "submit_ns ioctl_ns kernel_ns device_ns return_ns stage_ns pack_ns quant_ns audit_ns convert_ns",
            "pfl_ffn",
            tile_ctx,
        )
        t_vals.update(read_nonneg_ints(r, "out_copy_ns init_ns input_prep_ns input_cpu_ns", "pfl_ffn", tile_ctx))
        if first == 0:
            reject(
                t_vals["stage_ns"] > 0 and t_vals["quant_ns"] > 0,
                "cold_staging",
                "missing cold weight staging or quantization on first tile of FFN layer",
                stage_ns=t_vals["stage_ns"],
                quant_ns=t_vals["quant_ns"],
                **tile_ctx,
            )
            cold_staged_layers += 1
        else:
            reject(
                t_vals["stage_ns"] == 0 and t_vals["quant_ns"] == 0,
                "cold_staging",
                "unexpected duplicate weight staging or quantization on FFN tail tile",
                stage_ns=t_vals["stage_ns"],
                quant_ns=t_vals["quant_ns"],
                **tile_ctx,
            )
        reject(
            (t_vals["audit_ns"] > 0) if qualify else (t_vals["audit_ns"] == 0),
            "pfl_ffn",
            "PFL FFN audit_ns disagrees with qualification flag",
            qualify=qualify,
            audit_ns=t_vals["audit_ns"],
            **tile_ctx,
        )
        reject(
            t_vals["device_ns"] > 0 and 0 < t_vals["kernel_ns"] <= t_vals["ioctl_ns"] <= t_vals["submit_ns"],
            "pfl_ffn",
            "invalid PFL FFN device/kernel/ioctl/submit envelope ordering",
            timings=t_vals,
            **tile_ctx,
        )
        components = {
            k: t_vals[k]
            for k in (
                "stage_ns",
                "quant_ns",
                "audit_ns",
                "convert_ns",
                "pack_ns",
                "init_ns",
                "device_ns",
                "return_ns",
                "out_copy_ns",
            )
        }
        components["prep_other_ns"] = (
            t_vals["input_prep_ns"] - t_vals["init_ns"] - t_vals["stage_ns"] - t_vals["pack_ns"]
        )
        components["kernel_other_ns"] = (
            t_vals["kernel_ns"] - t_vals["device_ns"] - t_vals["return_ns"] - t_vals["out_copy_ns"]
        )
        components["ioctl_other_ns"] = t_vals["ioctl_ns"] - t_vals["kernel_ns"]
        components["submit_other_ns"] = t_vals["submit_ns"] - t_vals["input_prep_ns"] - t_vals["ioctl_ns"]
        reject(
            min(components.values()) >= 0,
            "pfl_ffn",
            "negative exclusive PFL FFN nested timing component",
            components=components,
            **tile_ctx,
        )
        counters.update(c_launch)
        counters.update(c_ret)
        counters["launches"] += 1
        exclusive.update(components)
        envelopes.update(
            {k: t_vals[k] for k in ("submit_ns", "ioctl_ns", "kernel_ns", "input_prep_ns", "input_cpu_ns")}
        )

    expected_layer_seq = [layer for layer in range(actual_layers) for _ in range(2)]
    reject(
        [e.get("layer") for e in applies] == expected_layer_seq
        and [(e.get("layer"), e.get("role")) for e in role_times]
        == [(e.get("layer"), e.get("role")) for e in applies],
        "pfl_ffn",
        "PFL_APPLY / PFL_ROLE_TIME per-layer role coverage mismatch",
        **context,
    )
    for layer in range(actual_layers):
        pair = applies[2 * layer : 2 * layer + 2]
        reject(
            {e.get("role") for e in pair} == {"gate", "up"}
            and [e.get("same_pair") for e in pair] == [0, 1]
            and all(
                e.get("positions") == positions
                and e.get("returned") == 2048 * positions
                and e.get("native_skipped") == 1
                for e in pair
            ),
            "pfl_ffn",
            f"PFL_APPLY pair identity or native bypass mismatch at layer {layer}",
            pfl_layer=layer,
            pair=pair,
            **context,
        )
    for rt in role_times:
        vals = read_nonneg_ints(rt, "positions wall_ns publish_ns", "pfl_ffn", context)
        reject(
            vals["positions"] == positions and vals["wall_ns"] >= vals["publish_ns"] >= 0,
            "pfl_ffn",
            "invalid PFL_ROLE_TIME wall/publish boundary",
            role_time=rt,
            **context,
        )
        exclusive["publish_ns"] += vals["publish_ns"]
        envelopes[f"{rt['role']}_wall_ns"] += vals["wall_ns"]

    return {
        "actual_ffn_layers": actual_layers,
        "physical": dict(counters),
        "nonoverlap_wall_ns": dict(exclusive),
        "inclusive_and_cpu_ns": dict(envelopes),
        "cold_staged_layers": cold_staged_layers,
    }


def check_qkv_events(
    launches: list[dict[str, Any]],
    applies: list[dict[str, Any]],
    qkv_layers: int,
    positions: int,
    expected_converter: str,
    context: dict[str, Any],
) -> dict[str, Any]:
    if qkv_layers == 0:
        reject(
            not launches and not applies,
            "qkv",
            "unexpected QKV_LAUNCH or QKV_APPLY events when qkv_layers == 0",
            qkv_launches=len(launches),
            qkv_applies=len(applies),
            **context,
        )
        return {
            "qkv_layers": 0,
            "physical": {
                "launches": 0,
                "bytes": 0,
                "write_bytes": 0,
                "b_responses": 0,
                "cycles": 0,
                "signed_outputs": 0,
            },
            "timings_ns": {
                "stage_ns": 0,
                "ioctl_ns": 0,
                "quant_ns": 0,
                "convert_ns": 0,
            },
            "cold_staged_layers": 0,
        }

    reject(qkv_layers == 18, "qkv", "unexpected qkv_layers in Gen3 sweep", qkv_layers=qkv_layers, **context)
    expected_tiles = [
        (layer, first, min(8, positions - first))
        for layer in range(qkv_layers)
        for first in range(0, positions, 8)
    ]
    obs_tiles = [(x.get("layer"), x.get("first"), x.get("batch")) for x in launches]
    reject(
        obs_tiles == expected_tiles,
        "qkv",
        "missing, extra, or out-of-order QKV_LAUNCH sequence",
        expected_tiles=expected_tiles,
        observed_tiles=obs_tiles,
        **context,
    )

    counters: Counter[str] = Counter()
    timings: Counter[str] = Counter()
    cold_staged_layers = 0
    for (layer, first, b), x in zip(expected_tiles, launches):
        payload = 1536 * b * 8
        tile_ctx = {**context, "qkv_layer": layer, "tile_first": first, "batch": b}
        reject(
            x.get("backend") == "physical"
            and x.get("converter") == expected_converter
            and x.get("flags") == 0
            and x.get("rows") == 1536
            and x.get("bytes") == 1044480 + 688 * b
            and x.get("write_bytes") == payload
            and isinstance(x.get("b_responses"), int)
            and payload // 256 <= x["b_responses"] <= payload // 16,
            "qkv",
            "QKV_LAUNCH geometry, converter, byte count, or AXI B-response mismatch",
            launch=x,
            **tile_ctx,
        )
        c_vals = read_nonneg_ints(x, "bytes write_bytes b_responses cycles", "qkv", tile_ctx)
        t_vals = read_nonneg_ints(x, "stage_ns ioctl_ns quant_ns convert_ns", "qkv", tile_ctx)
        reject(
            c_vals["cycles"] >= 43 * b + 65280 and t_vals["ioctl_ns"] > 0,
            "qkv",
            "invalid QKV physical cycles or ioctl_ns",
            observed_cycles=c_vals["cycles"],
            min_cycles=43 * b + 65280,
            ioctl_ns=t_vals["ioctl_ns"],
            **tile_ctx,
        )
        if first == 0:
            reject(
                t_vals["stage_ns"] > 0 and t_vals["quant_ns"] > 0,
                "cold_staging",
                "missing cold weight staging or quantization on first tile of QKV layer",
                stage_ns=t_vals["stage_ns"],
                quant_ns=t_vals["quant_ns"],
                **tile_ctx,
            )
            cold_staged_layers += 1
        else:
            reject(
                t_vals["stage_ns"] == 0 and t_vals["quant_ns"] == 0,
                "cold_staging",
                "unexpected duplicate weight staging or quantization on QKV tail tile",
                stage_ns=t_vals["stage_ns"],
                quant_ns=t_vals["quant_ns"],
                **tile_ctx,
            )
        counters.update(c_vals)
        counters["launches"] += 1
        counters["signed_outputs"] += 1536 * b
        timings.update(t_vals)

    roles = {"q": 1024, "k": 256, "v": 256}
    expected_applies = [(layer, role) for layer in range(qkv_layers) for role in roles]
    reject(
        sorted((v.get("layer"), v.get("role")) for v in applies) == sorted(expected_applies),
        "qkv",
        "QKV_APPLY role coverage mismatch",
        **context,
    )
    for layer in range(qkv_layers):
        pending = 7
        for v in (r for r in applies if r.get("layer") == layer):
            role = v.get("role")
            reject(role in ("q", "k", "v"), "qkv", "unknown QKV role", role=role, **context)
            pending &= ~(1 << ("q", "k", "v").index(role))
            reject(
                v.get("positions") == positions
                and v.get("native_skipped") == 1
                and v.get("rows") == roles[role]
                and v.get("pending") == pending,
                "qkv",
                f"QKV_APPLY stride/pending mask mismatch at layer {layer} role {role}",
                qkv_layer=layer,
                apply=v,
                expected_pending=pending,
                **context,
            )
        reject(pending == 0, "qkv", f"incomplete QKV role publication at layer {layer}", **context)

    return {
        "qkv_layers": qkv_layers,
        "physical": dict(counters),
        "timings_ns": dict(timings),
        "cold_staged_layers": cold_staged_layers,
    }


def pinpoint_q40_counterexample(
    act: bytes,
    weights: bytes,
    scores_bytes: bytes,
    batch: int,
    rows: int,
) -> dict[str, Any]:
    got = struct.unpack(f"<{batch * rows}q", scores_bytes)
    for r in range(rows):
        w_row = r * 680
        for t in range(batch):
            a_col = t * 680
            acc = 0
            for k in range(20):
                w_off = w_row + k * 34
                a_off = a_col + k * 34
                scale_w = struct.unpack_from("<e", weights, w_off)[0]
                scale_a = struct.unpack_from("<e", act, a_off)[0]
                if not (math.isfinite(scale_w) and math.isfinite(scale_a)):
                    return {"row": r, "token": t, "error": "non_finite_binary16_scale"}
                dot = sum(
                    int.from_bytes(act[a_off + i : a_off + i + 1], "little", signed=True)
                    * int.from_bytes(weights[w_off + i : w_off + i + 1], "little", signed=True)
                    for i in range(2, 34)
                )
                term = math.floor(math.ldexp(float(dot) * scale_a * scale_w, 40))
                acc += int(term)
            observed = got[batch * r + t]
            if acc != observed:
                return {
                    "row": r,
                    "token": t,
                    "expected_q40": acc,
                    "observed_q40": observed,
                    "delta_q40": observed - acc,
                }
    return {"error": "c_oracle_rejected_tile_without_python_diff"}


class OfflineQ40Verifier:
    """Compiles installed independent_scores.c and verifies binary Q40 traces against local GGUF."""

    def __init__(self, gguf_path: Path, oracle_source_dir: Path, need_qkv: bool) -> None:
        obs_gguf = sha256_file(gguf_path)
        reject(
            obs_gguf == MODEL_SHA256,
            "gguf_pin",
            "local GGUF SHA-256 mismatch",
            path=str(gguf_path),
            expected=MODEL_SHA256,
            observed=obs_gguf,
        )
        c_path = oracle_source_dir / "independent_scores.c"
        obs_c = sha256_file(c_path)
        allowed_c = (
            {INDEPENDENT_SCORES_SHA256_GEN3}
            if need_qkv
            else {INDEPENDENT_SCORES_SHA256_GEN3, INDEPENDENT_SCORES_SHA256_GEN2}
        )
        reject(
            obs_c in allowed_c,
            "oracle_source_pin",
            "independent_scores.c SHA-256 mismatch",
            path=str(c_path),
            allowed=sorted(allowed_c),
            observed=obs_c,
        )
        self.c_path = c_path
        self.c_sha256 = obs_c
        self.gguf_path = gguf_path
        self.has_check_rows = obs_c == INDEPENDENT_SCORES_SHA256_GEN3

        ffn_manifest = oracle_source_dir / "weights.json"
        obs_ffn = sha256_file(ffn_manifest)
        reject(
            obs_ffn == FFN_WEIGHTS_JSON_SHA256,
            "oracle_source_pin",
            "weights.json SHA-256 mismatch",
            path=str(ffn_manifest),
            expected=FFN_WEIGHTS_JSON_SHA256,
            observed=obs_ffn,
        )
        self.weights: dict[tuple[str, int], list[tuple[str, int, bytes]]] = {}
        manifests = [("weights.json", "layer", FFN_WEIGHTS_JSON_SHA256)]
        if need_qkv:
            manifests.append(("qkv_weights.json", "qkv", QKV_WEIGHTS_JSON_SHA256))

        with gguf_path.open("rb") as handle:
            for filename, group, expected_sha in manifests:
                mpath = oracle_source_dir / filename
                obs_m = sha256_file(mpath)
                reject(
                    obs_m == expected_sha,
                    "oracle_source_pin",
                    f"{filename} SHA-256 mismatch",
                    path=str(mpath),
                    expected=expected_sha,
                    observed=obs_m,
                )
                doc = json.loads(mpath.read_text())
                reject(doc.get("model_sha256") == MODEL_SHA256, "oracle_source_pin", f"{filename} model_sha256 mismatch")
                for tensor in doc["tensors"]:
                    handle.seek(tensor["offset"])
                    data = handle.read(tensor["bytes"])
                    obs_t = hashlib.sha256(data).hexdigest()
                    reject(
                        obs_t == tensor["sha256"],
                        "gguf_tensor_pin",
                        f"GGUF weight tensor digest mismatch for {tensor['name']}",
                        tensor=tensor["name"],
                        expected=tensor["sha256"],
                        observed=obs_t,
                    )
                    layer = int(tensor["name"].split(".")[1])
                    self.weights.setdefault((group, layer), []).append((tensor["name"], int(tensor["dims"][1]), data))

    def verify_traces(
        self,
        model_dir: Path,
        jobs: list[dict[str, Any]],
    ) -> dict[str, Any]:
        checked_counts = {"layer": 0, "qkv": 0}
        trace_hashes: dict[str, str] = {}
        expected_trace_files: set[str] = set()

        with tempfile.TemporaryDirectory() as tmp:
            lib_path = Path(tmp) / "independent_scores.so"
            subprocess.run(
                ["cc", "-O3", "-fno-fast-math", "-fPIC", "-shared", str(self.c_path), "-o", str(lib_path), "-lm"],
                check=True,
            )
            lib = ctypes.CDLL(str(lib_path))
            if self.has_check_rows:
                check_rows = lib.check_rows
                check_rows.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
                check_rows.restype = ctypes.c_int
                check_tile = None
            else:
                check_rows = None
                check_tile = lib.check_tile
                check_tile.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
                check_tile.restype = ctypes.c_int

            for job in jobs:
                tag = job["label"]
                positions = job["positions"]
                for group, layers, rows, magic in job["groups"]:
                    for layer in range(layers):
                        trace_path = model_dir / f"{tag}.trace.{group}{layer:02d}"
                        expected_trace_files.add(trace_path.name)
                        obs_sha = sha256_file(trace_path)
                        if "expected_sha256" in job and trace_path.name in job["expected_sha256"]:
                            exp_sha = job["expected_sha256"][trace_path.name]
                            reject(
                                obs_sha == exp_sha,
                                "trace_sha256",
                                f"trace file SHA-256 differs from runs.jsonl receipt for {trace_path.name}",
                                trace_file=trace_path.name,
                                expected=exp_sha,
                                observed=obs_sha,
                            )
                        with trace_path.open("rb") as f:
                            for first in range(0, positions, 8):
                                b = min(8, positions - first)
                                hdr = f.read(16)
                                reject(
                                    len(hdr) == 16 and struct.unpack("<4I", hdr) == (magic, first, b, rows),
                                    "trace_format",
                                    f"malformed Q40 trace header in {trace_path.name}",
                                    trace_file=trace_path.name,
                                    tile_first=first,
                                    expected_header=[magic, first, b, rows],
                                    observed_header=list(struct.unpack("<4I", hdr)) if len(hdr) == 16 else None,
                                )
                                act = f.read(b * 680)
                                reject(
                                    len(act) == b * 680,
                                    "trace_format",
                                    f"truncated Q8_0 activations in {trace_path.name}",
                                    trace_file=trace_path.name,
                                    tile_first=first,
                                )
                                tensors = self.weights[group, layer]
                                if check_rows is not None:
                                    for tensor_name, width, w_bytes in tensors:
                                        scores = f.read(b * width * 8)
                                        reject(
                                            len(scores) == b * width * 8,
                                            "trace_format",
                                            f"truncated signed Q40 scores in {trace_path.name}",
                                            trace_file=trace_path.name,
                                            tensor=tensor_name,
                                            tile_first=first,
                                        )
                                        rc = check_rows(act, w_bytes, scores, b, width)
                                        if rc != 0:
                                            diff = pinpoint_q40_counterexample(act, w_bytes, scores, b, width)
                                            reject(
                                                False,
                                                "q40_trace_arithmetic",
                                                f"signed Q40 mismatch against independent_scores.c in {trace_path.name}",
                                                trace_file=trace_path.name,
                                                group=group,
                                                layer=layer,
                                                tensor=tensor_name,
                                                tile_first=first,
                                                batch=b,
                                                c_return_code=rc,
                                                **diff,
                                            )
                                        checked_counts[group] += b * width
                                else:
                                    assert check_tile is not None and group == "layer"
                                    scores = f.read(b * 4096 * 8)
                                    reject(
                                        len(scores) == b * 4096 * 8,
                                        "trace_format",
                                        f"truncated signed Q40 tile in {trace_path.name}",
                                        trace_file=trace_path.name,
                                        tile_first=first,
                                    )
                                    rc = check_tile(act, tensors[0][2], tensors[1][2], scores, b)
                                    if rc != 0:
                                        half = b * 2048 * 8
                                        diff0 = pinpoint_q40_counterexample(act, tensors[0][2], scores[:half], b, 2048)
                                        if "row" in diff0:
                                            tname, diff = tensors[0][0], diff0
                                        else:
                                            tname = tensors[1][0]
                                            diff = pinpoint_q40_counterexample(act, tensors[1][2], scores[half:], b, 2048)
                                        reject(
                                            False,
                                            "q40_trace_arithmetic",
                                            f"signed Q40 mismatch against independent_scores.c in {trace_path.name}",
                                            trace_file=trace_path.name,
                                            group=group,
                                            layer=layer,
                                            tensor=tname,
                                            tile_first=first,
                                            batch=b,
                                            c_return_code=rc,
                                            **diff,
                                        )
                                    checked_counts["layer"] += b * 4096
                            extra = f.read(1)
                            reject(
                                extra == b"",
                                "trace_format",
                                f"extra trailing bytes in {trace_path.name}",
                                trace_file=trace_path.name,
                            )
                        trace_hashes[trace_path.name] = obs_sha

        observed_trace_files = {p.name for p in model_dir.glob("*.trace.*")}
        reject(
            observed_trace_files == expected_trace_files,
            "trace_inventory",
            "missing or extra binary Q40 trace files in model directory",
            missing=sorted(expected_trace_files - observed_trace_files),
            extra=sorted(observed_trace_files - expected_trace_files),
        )
        return {
            "independent_scores_c": str(self.c_path),
            "independent_scores_sha256": self.c_sha256,
            "gguf_path": str(self.gguf_path),
            "gguf_sha256": MODEL_SHA256,
            "trace_file_count": len(trace_hashes),
            "signed_q40_checked": checked_counts,
            "trace_sha256": dict(sorted(trace_hashes.items())),
        }


def check_parent_envelope(model_dir: Path) -> dict[str, Any]:
    parent = model_dir.parent
    present = [name for name in PARENT_ENVELOPE_FILES if (parent / name).is_file()]
    if not present:
        return {"present": False, "directory": str(parent)}
    missing = [name for name in PARENT_ENVELOPE_FILES if name not in present]
    reject(
        not missing,
        "parent_envelope",
        "partial board parent envelope around model directory",
        directory=str(parent),
        missing=missing,
    )

    for fname, allowed_status in (("head-start.json", {0}), ("head-end.json", {0, 2})):
        doc = json.loads((parent / fname).read_text())
        reject(
            doc.get("quiescent") == 1
            and doc.get("pending") == 0
            and doc.get("pl0_ref_hz") == 99999999
            and doc.get("status") in allowed_status,
            "parent_envelope",
            f"unexpected KHH1 shell state in {fname}",
            file=fname,
            observed=doc,
        )
    for fname in ("prefill-start.json", "prefill-end.json"):
        doc = json.loads((parent / fname).read_text())
        reject(
            doc.get("device_id") == 1346784305
            and doc.get("pl0_ref_hz") == 99999999
            and doc.get("buffer_bytes") == 67108864
            and doc.get("pending") == 0
            and doc.get("quiescent") == 1
            and doc.get("status") in {0, 2},
            "parent_envelope",
            f"unexpected PFL1 shell state in {fname}",
            file=fname,
            observed=doc,
        )

    head_fix = [json.loads(s) for s in (parent / "head-fixtures.jsonl").read_text().splitlines() if s.strip()]
    reject(
        len(head_fix) == 2
        and all(
            c.get("pass") is True
            and c.get("ioctl_errno") == 0
            and c.get("status") == 2
            and c.get("top_ids") == c.get("expected_top_ids")
            and all(p.get("match") is True and p.get("flags") == 0 for p in c.get("ports", []))
            for c in head_fix
        ),
        "parent_envelope",
        "head-fixtures.jsonl failed standalone KHH1 check",
    )

    head_tr = [json.loads(s) for s in (parent / "head-transport.jsonl").read_text().splitlines() if s.strip()]
    reject(
        len(head_tr) == 2 and [r.get("mode") for r in head_tr] == [0, 1] and all(r.get("cycles", 0) > 0 for r in head_tr),
        "parent_envelope",
        "head-transport.jsonl failed standalone transport check",
    )

    sha_lines = [s.strip() for s in (parent / "prefill-fixture-sha256.txt").read_text().splitlines() if s.strip()]
    reject(
        len(sha_lines) == 7 and all(s.endswith(": OK") for s in sha_lines),
        "parent_envelope",
        "prefill-fixture-sha256.txt failed fixture digest verification",
        lines=sha_lines,
    )

    pfl_fix = [json.loads(s) for s in (parent / "prefill-fixtures.jsonl").read_text().splitlines() if s.strip()]
    reject(
        [r.get("fixture") for r in pfl_fix] == ["signed_b1", "signed_b3", "storage_layer0_b8"]
        and all(r.get("match") is True and r.get("dma_pio_words") == 0 and r.get("dma_write_bytes", 0) > 0 for r in pfl_fix),
        "parent_envelope",
        "prefill-fixtures.jsonl failed standalone PFL1 fixture check",
    )

    competing_processes: list[str] = []
    for snap in ("host-before.txt", "host-after.txt"):
        text = (parent / snap).read_text()
        freqs = re.findall(r"/sys/devices/system/cpu/cpu[0-3]/cpufreq/scaling_cur_freq\s+(\d+)", text)
        reject(
            freqs == ["1333333", "1333333", "1333333", "1333333"],
            "parent_envelope",
            f"CPU frequency drift in {snap}",
            file=snap,
            observed_freqs=freqs,
        )
        for bad in ("unattended-upgr", "apt", "dpkg", "needrestart"):
            if bad in text and f"{snap}:{bad}" not in competing_processes:
                competing_processes.append(f"{snap}:{bad}")

    return {
        "present": True,
        "directory": str(parent),
        "pl0_ref_hz": 99999999,
        "pfl1_buffer_bytes": 67108864,
        "fixtures_all_pass": True,
        "competing_maintenance_markers": competing_processes,
    }


def request_timing_metrics(record: dict[str, Any], body_stage_ns: int = 0) -> dict[str, float]:
    elapsed_s = float(record["elapsed_s"])
    ttft_s = float(record["ttft_s"])
    prefill_s = float(record["prefill_s"])
    stage_s = body_stage_ns * 1e-9
    return {
        "app_tps": 16.0 / elapsed_s,
        "tail_tps": 15.0 / (elapsed_s - ttft_s),
        "ttft_s": ttft_s,
        "prefill_s": prefill_s,
        "post_prefill_first_token_s": ttft_s - prefill_s,
        "elapsed_s": elapsed_s,
        "cold_stage_ms": body_stage_ns / 1e6,
        "cold_stage_fraction_of_ttft": stage_s / ttft_s if ttft_s > 0 else 0.0,
        "cold_stage_fraction_of_elapsed": stage_s / elapsed_s if elapsed_s > 0 else 0.0,
    }


def dict_medians(samples: list[dict[str, Any]]) -> dict[str, float]:
    if not samples:
        return {}
    return {k: float(median(s[k] for s in samples)) for k in samples[0]}


def build_arm_timed_summary(
    timed_records: dict[tuple[int, str, str], dict[str, Any]],
    timed_stage_ns: dict[tuple[int, str, str], int],
    arm: str,
    round_count: int,
) -> dict[str, Any]:
    rounds: list[dict[str, Any]] = []
    for rnd in range(1, round_count + 1):
        s = timed_records[rnd, "short", arm]
        g = timed_records[rnd, "storage", arm]
        s_stage = timed_stage_ns[rnd, "short", arm]
        g_stage = timed_stage_ns[rnd, "storage", arm]
        pair_elapsed = s["elapsed_s"] + g["elapsed_s"]
        pair_decode = (s["elapsed_s"] - s["ttft_s"]) + (g["elapsed_s"] - g["ttft_s"])
        pair_ttft = s["ttft_s"] + g["ttft_s"]
        pair_prefill = s["prefill_s"] + g["prefill_s"]
        pair_stage_ns = s_stage + g_stage
        pair_stage_s = pair_stage_ns * 1e-9
        rounds.append(
            {
                "round": rnd,
                "app_tps": 32.0 / pair_elapsed,
                "tail_tps": 30.0 / pair_decode,
                "pair_elapsed_s": pair_elapsed,
                "pair_ttft_s": pair_ttft,
                "pair_prefill_s": pair_prefill,
                "short_ttft_s": s["ttft_s"],
                "storage_ttft_s": g["ttft_s"],
                "pair_cold_stage_ms": pair_stage_ns / 1e6,
                "short_cold_stage_ms": s_stage / 1e6,
                "storage_cold_stage_ms": g_stage / 1e6,
                "diagnostic_ex_cold_stage_app_tps": (
                    32.0 / (pair_elapsed - pair_stage_s) if pair_elapsed > pair_stage_s else 0.0
                ),
            }
        )
    by_prompt = {
        p: dict_medians(
            [
                request_timing_metrics(timed_records[rnd, p, arm], timed_stage_ns[rnd, p, arm])
                for rnd in range(1, round_count + 1)
            ]
        )
        for p in ("short", "storage")
    }
    return {
        "rounds": rounds,
        "median_app_tps": float(median(x["app_tps"] for x in rounds)),
        "median_tail_tps": float(median(x["tail_tps"] for x in rounds)),
        "median_pair_ttft_s": float(median(x["pair_ttft_s"] for x in rounds)),
        "median_pair_prefill_s": float(median(x["pair_prefill_s"] for x in rounds)),
        "median_pair_cold_stage_ms": float(median(x["pair_cold_stage_ms"] for x in rounds)),
        "median_diagnostic_ex_cold_stage_app_tps": float(
            median(x["diagnostic_ex_cold_stage_app_tps"] for x in rounds)
        ),
        "by_prompt": by_prompt,
    }


def paired_contrast(candidate: dict[str, Any], control: dict[str, Any]) -> dict[str, Any]:
    c_rounds = candidate["rounds"]
    b_rounds = control["rounds"]
    n = len(c_rounds)
    e2e_fracs = [c["app_tps"] / b["app_tps"] - 1.0 for c, b in zip(c_rounds, b_rounds)]
    tail_fracs = [c["tail_tps"] / b["tail_tps"] - 1.0 for c, b in zip(c_rounds, b_rounds)]
    ttft_deltas = [c["pair_ttft_s"] - b["pair_ttft_s"] for c, b in zip(c_rounds, b_rounds)]
    ttft_fracs = [c["pair_ttft_s"] / b["pair_ttft_s"] - 1.0 for c, b in zip(c_rounds, b_rounds)]
    short_ttft_deltas = [c["short_ttft_s"] - b["short_ttft_s"] for c, b in zip(c_rounds, b_rounds)]
    storage_ttft_deltas = [c["storage_ttft_s"] - b["storage_ttft_s"] for c, b in zip(c_rounds, b_rounds)]
    wins = sum(x > 0.0 for x in e2e_fracs)
    med_e2e = float(median(e2e_fracs))
    return {
        "round_count": n,
        "e2e_app_tps": {
            "fraction_by_round": e2e_fracs,
            "median_fraction": med_e2e,
            "wins": wins,
            "all_rounds_positive": wins == n,
            "rate_gate_3pct_pass": wins == n and (1.0 + med_e2e) >= 1.03,
        },
        "post_first_decode_tps": {
            "fraction_by_round": tail_fracs,
            "median_fraction": float(median(tail_fracs)),
            "wins": sum(x > 0.0 for x in tail_fracs),
        },
        "pair_ttft_s": {
            "delta_s_by_round": ttft_deltas,
            "fraction_by_round": ttft_fracs,
            "median_delta_s": float(median(ttft_deltas)),
            "median_fraction": float(median(ttft_fracs)),
        },
        "short_ttft_delta_median_s": float(median(short_ttft_deltas)),
        "storage_ttft_delta_median_s": float(median(storage_ttft_deltas)),
    }


def dispersion_summary(values: list[float]) -> dict[str, float]:
    med = float(median(values))
    sd = float(stdev(values)) if len(values) >= 2 else 0.0
    avg = float(mean(values))
    return {
        "min": float(min(values)),
        "max": float(max(values)),
        "median": med,
        "mad": float(median(abs(x - med) for x in values)),
        "sample_sd": sd,
        "sample_cv": sd / avg if avg > 0 else 0.0,
    }


def verify_manifest_gen2(manifest: dict[str, Any], allow_synthetic: bool) -> bool:
    is_synthetic = manifest.get("synthetic") is True
    if is_synthetic:
        reject(
            allow_synthetic,
            "manifest",
            "synthetic Gen2 manifest rejected without --allow-synthetic",
            synthetic=True,
        )
    else:
        reject("synthetic" not in manifest, "manifest", "invalid synthetic field in Gen2 manifest")
    reject(
        manifest.get("firmware_sha256") == FIRMWARE_SHA256
        and manifest.get("model_sha256") == MODEL_SHA256
        and manifest.get("cpu_khz") == "1333333",
        "manifest",
        "Gen2 manifest firmware_sha256, model_sha256, or cpu_khz mismatch",
        firmware_sha256=manifest.get("firmware_sha256"),
        model_sha256=manifest.get("model_sha256"),
        cpu_khz=manifest.get("cpu_khz"),
    )
    reject(
        isinstance(manifest.get("begin"), str)
        and isinstance(manifest.get("end"), str)
        and datetime.datetime.fromisoformat(manifest["begin"]) <= datetime.datetime.fromisoformat(manifest["end"]),
        "manifest",
        "Gen2 manifest missing or inverted begin/end timestamps",
    )
    expected_plan = [list(x) for x in gen2_schedule()]
    reject(
        manifest.get("plan") == expected_plan,
        "manifest",
        "Gen2 manifest plan differs from immutable 32-case schedule",
    )
    sw = manifest.get("software")
    reject(isinstance(sw, dict), "manifest", "Gen2 manifest missing software digest map")
    by_name = {Path(k).name: v for k, v in sw.items()}
    reject(
        len(by_name) == len(sw) and by_name == GEN2_SOFTWARE_DIGESTS,
        "manifest",
        "Gen2 manifest software SHA-256 map mismatch",
        missing=sorted(set(GEN2_SOFTWARE_DIGESTS) - set(by_name)),
        extra=sorted(set(by_name) - set(GEN2_SOFTWARE_DIGESTS)),
        mismatched={
            k: {"expected": GEN2_SOFTWARE_DIGESTS[k], "observed": by_name.get(k)}
            for k in GEN2_SOFTWARE_DIGESTS
            if by_name.get(k) != GEN2_SOFTWARE_DIGESTS[k]
        },
    )
    return is_synthetic


def verify_manifest_gen3(manifest: dict[str, Any], allow_synthetic: bool) -> bool:
    is_synthetic = manifest.get("synthetic") is True
    if is_synthetic:
        reject(
            allow_synthetic,
            "manifest",
            "synthetic Gen3 manifest rejected without --allow-synthetic",
            synthetic=True,
        )
    else:
        reject("synthetic" not in manifest, "manifest", "invalid synthetic field in Gen3 manifest")
    reject(
        manifest.get("source") == GEN3_SOURCE_COMMIT
        and manifest.get("program_sha256") == GEN3_PROGRAM_SHA256
        and manifest.get("timed_rounds") == 4
        and manifest.get("oracles") == ORACLE_DIGESTS,
        "manifest",
        "Gen3 manifest source commit, program_sha256, timed_rounds, or oracles mismatch",
    )
    reject(
        isinstance(manifest.get("begin"), str)
        and isinstance(manifest.get("end"), str)
        and datetime.datetime.fromisoformat(manifest["begin"]) <= datetime.datetime.fromisoformat(manifest["end"]),
        "manifest",
        "Gen3 manifest missing or inverted begin/end timestamps",
    )
    for section_key, expected_map in (("inputs", GEN3_INPUT_DIGESTS), ("common_software", GEN3_COMMON_DIGESTS)):
        sec = manifest.get(section_key)
        reject(isinstance(sec, dict), "manifest", f"Gen3 manifest missing {section_key}")
        by_name = {Path(k).name: v for k, v in sec.items()}
        reject(
            len(by_name) == len(sec) and by_name == expected_map,
            "manifest",
            f"Gen3 manifest {section_key} SHA-256 map mismatch",
            section=section_key,
            mismatched={
                k: {"expected": expected_map[k], "observed": by_name.get(k)}
                for k in expected_map
                if by_name.get(k) != expected_map[k]
            },
        )
    return is_synthetic


def analyze_gen2(
    model_dir: Path,
    gguf_path: Path,
    oracle_source_dir: Path,
    oracles: dict[str, Any],
    baseline_ref: dict[str, Any],
    allow_synthetic: bool = False,
) -> dict[str, Any]:
    manifest_path = model_dir / "manifest.json"
    runs_path = model_dir / "runs.jsonl"
    manifest_sha = sha256_file(manifest_path)
    manifest = json.loads(manifest_path.read_text())
    is_synthetic = verify_manifest_gen2(manifest, allow_synthetic=allow_synthetic)
    envelope = check_parent_envelope(model_dir)

    runs_sha256 = sha256_file(runs_path)
    raw_runs = runs_path.read_bytes()
    records = [json.loads(line) for line in raw_runs.decode().splitlines() if line.strip()]
    plan = gen2_schedule()
    reject(
        len(records) == len(plan) == 32,
        "schedule",
        "Gen2 requires all 32 immutable campaign receipts",
        expected_count=32,
        observed_count=len(records),
    )

    expected_stderr_files = {f"{gen2_label(*case)}.stderr" for case in plan}
    observed_stderr_files = {p.name for p in model_dir.glob("*.stderr")}
    reject(
        observed_stderr_files == expected_stderr_files,
        "raw_inventory",
        "missing or extra .stderr logs in Gen2 model directory",
        missing=sorted(expected_stderr_files - observed_stderr_files),
        extra=sorted(observed_stderr_files - expected_stderr_files),
    )

    timed_records: dict[tuple[int, str, str], dict[str, Any]] = {}
    timed_stage_ns: dict[tuple[int, str, str], int] = {}
    stage_breakdowns: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    noise_windows: list[dict[str, Any]] = []
    qualify_summaries: list[dict[str, Any]] = []
    holdout_untimed: dict[str, dict[str, Any]] = {}
    trace_jobs: list[dict[str, Any]] = []
    khh_stage_ns_samples: list[int] = []

    for line_no, ((prompt, depth, rnd, audit), rec) in enumerate(zip(plan, records), 1):
        tag = gen2_label(prompt, depth, rnd, audit)
        arm = f"L{depth}"
        actual_ffn = GEN2_REQUESTED_TO_ACTUAL_FFN[depth]
        ctx = {"line": line_no, "label": tag, "expected_case": [prompt, depth, rnd, audit]}

        reject(
            rec.get("prompt") == prompt
            and rec.get("requested_layers") == depth
            and rec.get("arm") == arm
            and type(rec.get("round")) is int
            and rec.get("round") == rnd
            and type(rec.get("verified")) is bool
            and rec.get("verified") is audit
            and rec.get("exact") is True
            and rec.get("pool") == "pinned"
            and rec.get("poll") == 0,
            "schedule",
            "Gen2 record out of schedule or altered configuration",
            observed_case=[rec.get("prompt"), rec.get("requested_layers"), rec.get("round"), rec.get("verified")],
            observed_arm=rec.get("arm"),
            **ctx,
        )
        reject(
            rec.get("actual_layers") == list(range(actual_ffn)),
            "actual_layers",
            "Gen2 actual_layers violates 0/1/4/17 executed FFN layer contract",
            expected_actual_layers=list(range(actual_ffn)),
            observed_actual_layers=rec.get("actual_layers"),
            **ctx,
        )
        check_token_and_timing_oracle(rec, prompt, oracles, ctx)

        stdout_path = model_dir / f"{tag}.json"
        stderr_path = model_dir / f"{tag}.stderr"
        stdout_sha = sha256_file(stdout_path)
        stderr_sha = sha256_file(stderr_path)
        raw_json = json.loads(stdout_path.read_text())
        reject(
            all(raw_json.get(k) == rec.get(k) for k in raw_json),
            "raw_receipt_match",
            "per-request JSON differs from runs.jsonl record",
            **ctx,
        )
        raw_stderr = stderr_path.read_text()
        reject(
            "PFL_FAIL" not in raw_stderr and not parse_log_events(raw_stderr, "PFL_NATIVE"),
            "pfl_ffn",
            "PFL_FAIL or PFL_NATIVE fallback present in stderr",
            **ctx,
        )

        pool_events = parse_log_events(raw_stderr, "GEMMA_POOL")
        worker_events = parse_log_events(raw_stderr, "GEMMA_POOL_WORKER")
        reject(
            len(pool_events) == 1
            and pool_events[0].get("mode") == "pinned"
            and pool_events[0].get("members") == 3
            and pool_events[0].get("checked") == 3
            and pool_events[0].get("poll") == 0
            and worker_events == rec.get("workers")
            and sorted(w.get("cpus") for w in worker_events) == [0, 1, 2]
            and len({w.get("tid") for w in worker_events}) == 3,
            "worker_affinity",
            "worker affinity or pinned pool verification failed",
            pool=pool_events,
            workers=worker_events,
            **ctx,
        )
        khh_stage = parse_log_events(raw_stderr, "KHH_STAGE")
        if khh_stage:
            reject(
                len(khh_stage) == 1
                and khh_stage[0].get("layout_bytes") == 178259296
                and isinstance(khh_stage[0].get("staging_ns"), int)
                and khh_stage[0]["staging_ns"] > 0,
                "khh1_head",
                "malformed KHH_STAGE receipt",
                khh_stage=khh_stage,
                **ctx,
            )
            khh_stage_ns_samples.append(khh_stage[0]["staging_ns"])

        dma_ev = parse_log_events(raw_stderr, "KHH_DMA")
        hook_ev = parse_log_events(raw_stderr, "KHH_HOOK")
        dec_ev = parse_log_events(raw_stderr, "KHH_DECISION")
        reject(
            dma_ev == rec.get("head_dma")
            and hook_ev == rec.get("head_hooks")
            and dec_ev == rec.get("head_token_decisions"),
            "raw_receipt_match",
            "KHH1 events in runs.jsonl differ from raw stderr",
            **ctx,
        )
        check_khh1_head(dma_ev, hook_ev, dec_ev, rec["output_ids"], ctx)

        pfl_launch = parse_log_events(raw_stderr, "PFL_LAUNCH")
        pfl_return = parse_log_events(raw_stderr, "PFL_RETURN")
        pfl_apply = parse_log_events(raw_stderr, "PFL_APPLY")
        pfl_roles = parse_log_events(raw_stderr, "PFL_ROLE_TIME")
        reject(
            pfl_launch == rec.get("pfl_launch")
            and pfl_return == rec.get("pfl_return")
            and pfl_apply == rec.get("pfl_apply")
            and pfl_roles == rec.get("pfl_roles"),
            "raw_receipt_match",
            "PFL1 events in runs.jsonl differ from raw stderr",
            **ctx,
        )
        ffn_stats = check_pfl_ffn_events(
            pfl_launch,
            pfl_return,
            pfl_apply,
            pfl_roles,
            actual_layers=actual_ffn,
            positions=POSITIONS[prompt],
            qualify=audit,
            expected_converter=None,
            context=ctx,
        )
        expected_q40_shadow = (4096 * POSITIONS[prompt] * actual_ffn) if audit else 0
        reject(
            rec.get("q40_shadow_outputs") == expected_q40_shadow,
            "pfl_ffn",
            "q40_shadow_outputs mismatch",
            expected=expected_q40_shadow,
            observed=rec.get("q40_shadow_outputs"),
            **ctx,
        )

        n_info = check_noise_window(rec.get("host_before"), ctx)
        noise_windows.append(
            {
                "line": line_no,
                "label": tag,
                "round": rnd,
                "prompt": prompt,
                "arm": arm,
                "actual_ffn_layers": actual_ffn,
                "qualify": audit,
                **n_info,
            }
        )

        trace_list = rec.get("trace_files")
        if audit:
            reject(
                isinstance(trace_list, list) and len(trace_list) == actual_ffn,
                "trace_inventory",
                "trace_files metadata count mismatch on Gen2 qualification run",
                expected_len=actual_ffn,
                observed_len=len(trace_list) if isinstance(trace_list, list) else None,
                **ctx,
            )
            exp_trace_shas: dict[str, str] = {}
            for layer_idx, item in enumerate(trace_list):
                expected_name = f"{tag}.trace.layer{layer_idx:02d}"
                reject(
                    item.get("layer") == layer_idx
                    and item.get("file") == expected_name
                    and item.get("gate") == f"blk.{layer_idx}.ffn_gate.weight"
                    and item.get("up") == f"blk.{layer_idx}.ffn_up.weight"
                    and item.get("positions") == POSITIONS[prompt]
                    and item.get("signed_q40_values") == 4096 * POSITIONS[prompt]
                    and isinstance(item.get("sha256"), str)
                    and len(item["sha256"]) == 64,
                    "trace_inventory",
                    f"malformed trace_files entry at layer {layer_idx}",
                    entry=item,
                    **ctx,
                )
                exp_trace_shas[expected_name] = item["sha256"]
            trace_jobs.append(
                {
                    "label": tag,
                    "positions": POSITIONS[prompt],
                    "groups": [("layer", actual_ffn, 4096, PFL_TRACE_MAGIC)],
                    "expected_sha256": exp_trace_shas,
                }
            )
            qualify_summaries.append(
                {
                    "label": tag,
                    "prompt": prompt,
                    "arm": arm,
                    "requested_layers": depth,
                    "actual_ffn_layers": actual_ffn,
                    "signed_q40_outputs": expected_q40_shadow,
                    "stdout_sha256": stdout_sha,
                    "stderr_sha256": stderr_sha,
                    "timing": request_timing_metrics(rec, ffn_stats["nonoverlap_wall_ns"]["stage_ns"]),
                }
            )
        else:
            reject(trace_list == [], "trace_inventory", "unexpected trace_files on untimed/timed non-audit run", **ctx)
            body_stage_ns = ffn_stats["nonoverlap_wall_ns"]["stage_ns"]
            if rnd > 0:
                timed_records[rnd, prompt, arm] = rec
                timed_stage_ns[rnd, prompt, arm] = body_stage_ns
                stage_breakdowns[prompt, arm].append(ffn_stats)
            else:
                reject(prompt == "holdout", "schedule", "unexpected untimed non-audit prompt", **ctx)
                holdout_untimed[arm] = {
                    "label": tag,
                    "arm": arm,
                    "requested_layers": depth,
                    "actual_ffn_layers": actual_ffn,
                    "quiet": n_info["quiet"],
                    "busy_cores_0_2": n_info["busy_cores_0_2"],
                    "stdout_sha256": stdout_sha,
                    "stderr_sha256": stderr_sha,
                    **request_timing_metrics(rec, body_stage_ns),
                }

    verifier = OfflineQ40Verifier(gguf_path=gguf_path, oracle_source_dir=oracle_source_dir, need_qkv=False)
    trace_report = verifier.verify_traces(model_dir=model_dir, jobs=trace_jobs)
    reject(
        trace_report["signed_q40_checked"]["layer"] == 3788800 and trace_report["trace_file_count"] == 55,
        "q40_trace_arithmetic",
        "unexpected total Gen2 verified Q40 score count",
        observed=trace_report["signed_q40_checked"],
    )

    arms_summary: dict[str, Any] = {}
    for depth in (0, 1, 4, 18):
        arm = f"L{depth}"
        actual_ffn = GEN2_REQUESTED_TO_ACTUAL_FFN[depth]
        summary = build_arm_timed_summary(timed_records, timed_stage_ns, arm=arm, round_count=3)
        arms_summary[arm] = {
            "requested_ffn_layers": depth,
            "actual_ffn_layers": actual_ffn,
            "is_in_cohort_native_reference": depth == 0,
            **summary,
        }

    vs_native = {
        f"L{depth}_actual{GEN2_REQUESTED_TO_ACTUAL_FFN[depth]}_vs_L0_native": paired_contrast(
            arms_summary[f"L{depth}"], arms_summary["L0"]
        )
        for depth in (1, 4, 18)
    }
    incremental = {
        "L1_vs_L0": paired_contrast(arms_summary["L1"], arms_summary["L0"]),
        "L4_vs_L1": paired_contrast(arms_summary["L4"], arms_summary["L1"]),
        "L18_actual17_vs_L4": paired_contrast(arms_summary["L18"], arms_summary["L4"]),
    }

    quiet_by_round = {rnd: all(w["quiet"] for w in noise_windows if w["round"] == rnd) for rnd in range(1, 4)}
    all_timed_quiet = all(quiet_by_round.values())
    competing = envelope.get("competing_maintenance_markers", [])
    cohort_quiet = all_timed_quiet and not competing

    holdout_l0_tps = holdout_untimed["L0"]["app_tps"]
    for arm, entry in holdout_untimed.items():
        entry["e2e_fraction_vs_holdout_L0"] = entry["app_tps"] / holdout_l0_tps - 1.0
        entry["ttft_delta_s_vs_holdout_L0"] = entry["ttft_s"] - holdout_untimed["L0"]["ttft_s"]

    prefill_medians = {
        prompt: {
            f"L{depth}": {
                section: dict_medians([s[section] for s in stage_breakdowns[prompt, f"L{depth}"]])
                for section in ("physical", "nonoverlap_wall_ns", "inclusive_and_cpu_ns")
            }
            for depth in (1, 4, 18)
        }
        for prompt in ("short", "storage")
    }

    l0_rounds_tps = [r["app_tps"] for r in arms_summary["L0"]["rounds"]]
    promotable_arms = [
        f"L{depth}"
        for depth in (1, 4, 18)
        if vs_native[f"L{depth}_actual{GEN2_REQUESTED_TO_ACTUAL_FFN[depth]}_vs_L0_native"]["e2e_app_tps"][
            "rate_gate_3pct_pass"
        ]
        and cohort_quiet
        and not is_synthetic
    ]

    return {
        "schema": "kv260-gen2-ffn-sweep-score-v1",
        "synthetic": is_synthetic,
        "evidence_class": "synthetic" if is_synthetic else ("quiet_physical" if cohort_quiet else "diagnostic_contended_physical"),
        "promotable": bool(promotable_arms),
        "promotable_arms": promotable_arms,
        "model_dir": str(model_dir),
        "runs_jsonl_sha256": runs_sha256,
        "manifest_sha256": manifest_sha,
        "receipt_count": 32,
        "timed_count": 24,
        "round_count": 3,
        "layer_sweep_contract": {
            "requested_layers": [0, 1, 4, 18],
            "actual_executed_ffn_layers": [0, 1, 4, 17],
            "final_layer_17_note": "Gemma block 17 gathers 1 logit position before FFN (n=1), so requested PFL_LAYERS=18 executes 17 actual FFN pairs (layers 0..16).",
            "schedule_order_note": "3 timed rounds (6 prompt sequences): short starts with L0/L1/L4 and storage starts with L4/L18/L0.",
        },
        "arms": arms_summary,
        "native_reference": {
            "in_cohort_arm": "L0",
            "in_cohort_actual_ffn_layers": 0,
            "in_cohort_median_app_tps": arms_summary["L0"]["median_app_tps"],
            "in_cohort_median_tail_tps": arms_summary["L0"]["median_tail_tps"],
            "in_cohort_dispersion": dispersion_summary(l0_rounds_tps),
            "prior_accepted_baseline_head_only": {
                "median_app_tps": baseline_ref["median_app_tps"],
                "median_tail_tps": baseline_ref["median_tail_tps"],
                "L0_vs_prior_baseline_median_fraction": (
                    arms_summary["L0"]["median_app_tps"] / baseline_ref["median_app_tps"] - 1.0
                ),
            },
        },
        "paired_vs_in_cohort_native_L0": vs_native,
        "paired_incremental_depth": incremental,
        "cold_staging": {
            "policy": "Fresh process per trial; immutable FFN layer weights copy once on tile first==0 inside timed prefill and must be 0 ns on tail tiles first>0.",
            "khh1_head_warmup_staging_median_ms": (
                float(median(khh_stage_ns_samples)) / 1e6 if khh_stage_ns_samples else None
            ),
            "median_pair_body_cold_stage_ms_by_arm": {
                arm: arms_summary[arm]["median_pair_cold_stage_ms"] for arm in GEN2_ARMS
            },
            "prefill_stage_medians": prefill_medians,
        },
        "holdout": {
            "excluded_from_primary_score": True,
            "positions": POSITIONS["holdout"],
            "arms": holdout_untimed,
        },
        "qualification_and_offline_q40_audit": {
            "runs": qualify_summaries,
            "offline_trace_verification": trace_report,
        },
        "noise": {
            "all_32_quiet": all(w["quiet"] for w in noise_windows),
            "all_timed_quiet": all_timed_quiet,
            "cohort_quiet": cohort_quiet,
            "quiet_by_round": quiet_by_round,
            "removed": 0,
            "windows": noise_windows,
        },
        "parent_envelope": envelope,
    }


def analyze_gen3(
    model_dir: Path,
    gguf_path: Path,
    oracle_source_dir: Path,
    oracles: dict[str, Any],
    baseline_ref: dict[str, Any],
    gen2_report: dict[str, Any] | None = None,
    allow_synthetic: bool = False,
) -> dict[str, Any]:
    manifest_path = model_dir / "manifest.json"
    runs_path = model_dir / "runs.jsonl"
    manifest_sha = sha256_file(manifest_path)
    manifest = json.loads(manifest_path.read_text())
    is_synthetic = verify_manifest_gen3(manifest, allow_synthetic=allow_synthetic)
    envelope = check_parent_envelope(model_dir)

    runs_sha256 = sha256_file(runs_path)
    raw_runs = runs_path.read_bytes()
    records = [json.loads(line) for line in raw_runs.decode().splitlines() if line.strip()]
    plan = gen3_schedule()
    reject(
        len(records) == len(plan) == 42,
        "schedule",
        "Gen3 requires all 42 immutable campaign receipts",
        expected_count=42,
        observed_count=len(records),
    )

    expected_stderr_files = {f"{gen3_label(*case)}.stderr" for case in plan}
    observed_stderr_files = {p.name for p in model_dir.glob("*.stderr")}
    reject(
        observed_stderr_files == expected_stderr_files,
        "raw_inventory",
        "missing or extra .stderr logs in Gen3 model directory",
        missing=sorted(expected_stderr_files - observed_stderr_files),
        extra=sorted(observed_stderr_files - expected_stderr_files),
    )

    timed_records: dict[tuple[int, str, str], dict[str, Any]] = {}
    timed_stage_ns: dict[tuple[int, str, str], int] = {}
    pfl_breakdowns: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    qkv_breakdowns: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    noise_windows: list[dict[str, Any]] = []
    qualify_summaries: list[dict[str, Any]] = []
    holdout_untimed: dict[str, dict[str, Any]] = {}
    trace_jobs: list[dict[str, Any]] = []
    khh_stage_ns_samples: list[int] = []

    for line_no, ((rnd, prompt, qkv, converter, qualify), rec) in enumerate(zip(plan, records), 1):
        tag = gen3_label(rnd, prompt, qkv, converter, qualify)
        arm = f"q{qkv}-{converter}"
        ctx = {"line": line_no, "label": tag, "expected_case": [rnd, prompt, qkv, converter, qualify]}

        reject(
            type(rec.get("round")) is int
            and rec.get("round") == rnd
            and rec.get("prompt") == prompt
            and rec.get("qkv_layers") == qkv
            and rec.get("converter") == converter
            and type(rec.get("qualify")) is bool
            and rec.get("qualify") is qualify
            and rec.get("arm") == arm,
            "schedule",
            "Gen3 record out of schedule or altered arm identity",
            observed_case=[
                rec.get("round"),
                rec.get("prompt"),
                rec.get("qkv_layers"),
                rec.get("converter"),
                rec.get("qualify"),
            ],
            observed_arm=rec.get("arm"),
            **ctx,
        )
        check_token_and_timing_oracle(rec, prompt, oracles, ctx)

        stdout_path = model_dir / f"{tag}.json"
        stderr_path = model_dir / f"{tag}.stderr"
        obs_stdout_sha = sha256_file(stdout_path)
        obs_stderr_sha = sha256_file(stderr_path)
        reject(
            obs_stdout_sha == rec.get("stdout_sha256") and obs_stderr_sha == rec.get("stderr_sha256"),
            "raw_receipt_sha256",
            "Gen3 raw stdout or stderr SHA-256 differs from runs.jsonl receipt",
            expected_stdout_sha256=rec.get("stdout_sha256"),
            observed_stdout_sha256=obs_stdout_sha,
            expected_stderr_sha256=rec.get("stderr_sha256"),
            observed_stderr_sha256=obs_stderr_sha,
            **ctx,
        )
        raw_json = json.loads(stdout_path.read_text())
        reject(
            all(raw_json.get(k) == rec.get(k) for k in raw_json),
            "raw_receipt_match",
            "per-request JSON differs from runs.jsonl record",
            **ctx,
        )
        raw_stderr = stderr_path.read_text()
        reject(
            "PFL_FAIL" not in raw_stderr and not parse_log_events(raw_stderr, "PFL_NATIVE"),
            "pfl_ffn",
            "PFL_FAIL or PFL_NATIVE fallback present in stderr",
            **ctx,
        )

        pool_events = parse_log_events(raw_stderr, "GEMMA_POOL")
        worker_events = parse_log_events(raw_stderr, "GEMMA_POOL_WORKER")
        reject(
            len(pool_events) == 1
            and pool_events[0].get("mode") == "pinned"
            and pool_events[0].get("members") == 3
            and pool_events[0].get("checked") == 3
            and pool_events[0].get("poll") == 0
            and sorted(w.get("cpus") for w in worker_events) == [0, 1, 2]
            and len({w.get("tid") for w in worker_events}) == 3,
            "worker_affinity",
            "worker affinity or pinned pool verification failed",
            pool=pool_events,
            workers=worker_events,
            **ctx,
        )
        khh_stage = parse_log_events(raw_stderr, "KHH_STAGE")
        if khh_stage:
            reject(
                len(khh_stage) == 1
                and khh_stage[0].get("layout_bytes") == 178259296
                and isinstance(khh_stage[0].get("staging_ns"), int)
                and khh_stage[0]["staging_ns"] > 0,
                "khh1_head",
                "malformed KHH_STAGE receipt",
                khh_stage=khh_stage,
                **ctx,
            )
            khh_stage_ns_samples.append(khh_stage[0]["staging_ns"])

        dma_ev = parse_log_events(raw_stderr, "KHH_DMA")
        hook_ev = parse_log_events(raw_stderr, "KHH_HOOK")
        dec_ev = parse_log_events(raw_stderr, "KHH_DECISION")
        check_khh1_head(dma_ev, hook_ev, dec_ev, rec["output_ids"], ctx)

        pfl_launch = parse_log_events(raw_stderr, "PFL_LAUNCH")
        pfl_return = parse_log_events(raw_stderr, "PFL_RETURN")
        pfl_apply = parse_log_events(raw_stderr, "PFL_APPLY")
        pfl_roles = parse_log_events(raw_stderr, "PFL_ROLE_TIME")
        ffn_stats = check_pfl_ffn_events(
            pfl_launch,
            pfl_return,
            pfl_apply,
            pfl_roles,
            actual_layers=17,
            positions=POSITIONS[prompt],
            qualify=qualify,
            expected_converter=converter,
            context=ctx,
        )

        qkv_launch = parse_log_events(raw_stderr, "QKV_LAUNCH")
        qkv_apply = parse_log_events(raw_stderr, "QKV_APPLY")
        qkv_stats = check_qkv_events(
            qkv_launch,
            qkv_apply,
            qkv_layers=qkv,
            positions=POSITIONS[prompt],
            expected_converter=converter,
            context=ctx,
        )

        expected_counts = {
            "PFL": {
                "tiles": len(pfl_launch),
                "signed_outputs": 17 * POSITIONS[prompt] * 4096,
                "cycles": sum(v["cycles"] for v in pfl_launch),
                "ioctl_ns": sum(v["ioctl_ns"] for v in pfl_launch),
                "convert_ns": sum(v["convert_ns"] for v in pfl_launch),
            },
            "QKV": {
                "tiles": len(qkv_launch),
                "signed_outputs": qkv * POSITIONS[prompt] * 1536,
                "cycles": sum(v["cycles"] for v in qkv_launch),
                "ioctl_ns": sum(v["ioctl_ns"] for v in qkv_launch),
                "convert_ns": sum(v["convert_ns"] for v in qkv_launch),
            },
        }
        reject(
            rec.get("counts") == expected_counts,
            "raw_receipt_match",
            "Gen3 logged counts summary disagrees with raw stderr events",
            expected_counts=expected_counts,
            observed_counts=rec.get("counts"),
            **ctx,
        )

        n_info = check_noise_window(rec.get("host_before"), ctx)
        noise_windows.append(
            {
                "line": line_no,
                "label": tag,
                "round": rnd,
                "prompt": prompt,
                "arm": arm,
                "actual_ffn_layers": 17,
                "qkv_layers": qkv,
                "converter": converter,
                "qualify": qualify,
                **n_info,
            }
        )

        total_body_stage_ns = (
            ffn_stats["nonoverlap_wall_ns"]["stage_ns"] + qkv_stats["timings_ns"]["stage_ns"]
        )
        if qualify:
            trace_jobs.append(
                {
                    "label": tag,
                    "positions": POSITIONS[prompt],
                    "groups": [
                        ("layer", 17, 4096, PFL_TRACE_MAGIC),
                        ("qkv", qkv, 1536, QKV_TRACE_MAGIC),
                    ],
                }
            )
            qualify_summaries.append(
                {
                    "label": tag,
                    "prompt": prompt,
                    "arm": arm,
                    "actual_ffn_layers": 17,
                    "qkv_layers": qkv,
                    "converter": converter,
                    "signed_q40_outputs": {
                        "ffn_layer": 17 * POSITIONS[prompt] * 4096,
                        "qkv": qkv * POSITIONS[prompt] * 1536,
                    },
                    "stdout_sha256": obs_stdout_sha,
                    "stderr_sha256": obs_stderr_sha,
                    "timing": request_timing_metrics(rec, total_body_stage_ns),
                }
            )
        elif rnd > 0:
            timed_records[rnd, prompt, arm] = rec
            timed_stage_ns[rnd, prompt, arm] = total_body_stage_ns
            pfl_breakdowns[prompt, arm].append(ffn_stats)
            qkv_breakdowns[prompt, arm].append(qkv_stats)
        else:
            reject(prompt == "holdout", "schedule", "unexpected untimed non-qualify prompt", **ctx)
            holdout_untimed[arm] = {
                "label": tag,
                "arm": arm,
                "actual_ffn_layers": 17,
                "qkv_layers": qkv,
                "converter": converter,
                "pfl_cold_stage_ms": ffn_stats["nonoverlap_wall_ns"]["stage_ns"] / 1e6,
                "qkv_cold_stage_ms": qkv_stats["timings_ns"]["stage_ns"] / 1e6,
                "quiet": n_info["quiet"],
                "busy_cores_0_2": n_info["busy_cores_0_2"],
                "stdout_sha256": obs_stdout_sha,
                "stderr_sha256": obs_stderr_sha,
                **request_timing_metrics(rec, total_body_stage_ns),
            }

    verifier = OfflineQ40Verifier(gguf_path=gguf_path, oracle_source_dir=oracle_source_dir, need_qkv=True)
    trace_report = verifier.verify_traces(model_dir=model_dir, jobs=trace_jobs)
    reject(
        trace_report["signed_q40_checked"] == {"layer": 7380992, "qkv": 2930688}
        and trace_report["trace_file_count"] == 210,
        "q40_trace_arithmetic",
        "unexpected total Gen3 verified Q40 score count",
        observed=trace_report["signed_q40_checked"],
    )

    arms_summary: dict[str, Any] = {}
    for qkv, converter in GEN3_ARMS_TUPLE:
        arm = f"q{qkv}-{converter}"
        summary = build_arm_timed_summary(timed_records, timed_stage_ns, arm=arm, round_count=4)
        arms_summary[arm] = {
            "requested_ffn_layers": 18,
            "actual_ffn_layers": 17,
            "qkv_layers": qkv,
            "converter": converter,
            "is_in_cohort_native_qkv_control": qkv == 0,
            **summary,
        }

    factorial_contrasts = {
        "qkv_effect_at_scalar__q18_scalar_vs_q0_scalar": paired_contrast(
            arms_summary["q18-scalar"], arms_summary["q0-scalar"]
        ),
        "qkv_effect_at_neon__q18_neon_vs_q0_neon": paired_contrast(
            arms_summary["q18-neon"], arms_summary["q0-neon"]
        ),
        "converter_effect_at_qkv0__q0_neon_vs_q0_scalar": paired_contrast(
            arms_summary["q0-neon"], arms_summary["q0-scalar"]
        ),
        "converter_effect_at_qkv18__q18_neon_vs_q18_scalar": paired_contrast(
            arms_summary["q18-neon"], arms_summary["q18-scalar"]
        ),
        "combined_q18_neon_vs_q0_scalar": paired_contrast(
            arms_summary["q18-neon"], arms_summary["q0-scalar"]
        ),
    }

    fastest_q0_rate = max(arms_summary[a]["median_app_tps"] for a in ("q0-scalar", "q0-neon"))
    fastest_q0_controls = [
        a for a in ("q0-scalar", "q0-neon") if arms_summary[a]["median_app_tps"] == fastest_q0_rate
    ]
    vs_fastest_q0 = {
        cand: {
            ctrl: paired_contrast(arms_summary[cand], arms_summary[ctrl])
            for ctrl in fastest_q0_controls
        }
        for cand in ("q18-scalar", "q18-neon")
    }

    quiet_by_round = {rnd: all(w["quiet"] for w in noise_windows if w["round"] == rnd) for rnd in range(1, 5)}
    all_timed_quiet = all(quiet_by_round.values())
    competing = envelope.get("competing_maintenance_markers", [])
    cohort_quiet = all_timed_quiet and not competing

    native_ref_block: dict[str, Any] = {
        "in_cohort_full_native_body_present": False,
        "in_cohort_note": (
            "All 4 Gen3 arms run PFL_LAYERS=18 (17 actual FFN layers on PFL1). "
            "q0-scalar and q0-neon are native-QKV controls, not full-native-body (FFN=0, QKV=0) controls."
        ),
        "in_cohort_q0_scalar_dispersion": dispersion_summary(
            [r["app_tps"] for r in arms_summary["q0-scalar"]["rounds"]]
        ),
        "fastest_in_cohort_q0_control": fastest_q0_controls,
        "prior_accepted_baseline_head_only": {
            "median_app_tps": baseline_ref["median_app_tps"],
            "median_tail_tps": baseline_ref["median_tail_tps"],
            "unpaired_median_fraction_by_arm": {
                arm: arms_summary[arm]["median_app_tps"] / baseline_ref["median_app_tps"] - 1.0
                for arm in GEN3_ARMS
            },
            "meets_3pct_over_prior_baseline_median": {
                arm: (arms_summary[arm]["median_app_tps"] / baseline_ref["median_app_tps"]) >= 1.03
                for arm in GEN3_ARMS
            },
        },
    }
    if gen2_report is not None:
        gen2_l0 = gen2_report["arms"]["L0"]["median_app_tps"]
        gen2_l18 = gen2_report["arms"]["L18"]["median_app_tps"]
        native_ref_block["paired_queue_gen2_cross_check"] = {
            "gen2_synthetic": gen2_report["synthetic"],
            "gen2_cohort_quiet": gen2_report["noise"]["cohort_quiet"],
            "gen2_L0_native_median_app_tps": gen2_l0,
            "gen2_L18_actual17_median_app_tps": gen2_l18,
            "gen3_q0_scalar_vs_gen2_L18_parity_fraction": (
                arms_summary["q0-scalar"]["median_app_tps"] / gen2_l18 - 1.0
            ),
            "unpaired_median_fraction_vs_gen2_L0_by_arm": {
                arm: arms_summary[arm]["median_app_tps"] / gen2_l0 - 1.0 for arm in GEN3_ARMS
            },
            "meets_3pct_over_gen2_L0_median": {
                arm: (arms_summary[arm]["median_app_tps"] / gen2_l0) >= 1.03 for arm in GEN3_ARMS
            },
        }

    holdout_base_tps = holdout_untimed["q0-scalar"]["app_tps"]
    for arm, entry in holdout_untimed.items():
        entry["e2e_fraction_vs_holdout_q0_scalar"] = entry["app_tps"] / holdout_base_tps - 1.0
        entry["ttft_delta_s_vs_holdout_q0_scalar"] = entry["ttft_s"] - holdout_untimed["q0-scalar"]["ttft_s"]

    stage_medians = {
        prompt: {
            arm: {
                "pfl_ffn": {
                    sec: dict_medians([s[sec] for s in pfl_breakdowns[prompt, arm]])
                    for sec in ("physical", "nonoverlap_wall_ns", "inclusive_and_cpu_ns")
                },
                "qkv": {
                    sec: dict_medians([s[sec] for s in qkv_breakdowns[prompt, arm]])
                    for sec in ("physical", "timings_ns")
                },
            }
            for arm in GEN3_ARMS
        }
        for prompt in ("short", "storage")
    }

    qkv_gate_over_fastest_q0 = {
        cand: all(vs_fastest_q0[cand][ctrl]["e2e_app_tps"]["rate_gate_3pct_pass"] for ctrl in fastest_q0_controls)
        for cand in ("q18-scalar", "q18-neon")
    }
    # Product promotion over the accepted native-body champion requires an interleaved full-native-body
    # control (or Gen2 L18 already promoted over L0 on the same profile). Without an interleaved FFN=0,QKV=0
    # arm in Gen3, standalone Gen3 can qualify QKV/converter effects and report diagnostic comparisons,
    # and only promotes if Gen2 L18 already passed its interleaved L0 gate AND Gen3 beats fastest q0 + native ref.
    gen2_l18_promoted = bool(gen2_report and "L18" in gen2_report.get("promotable_arms", []))
    promotable_arms = [
        cand
        for cand in ("q18-scalar", "q18-neon")
        if qkv_gate_over_fastest_q0[cand]
        and cohort_quiet
        and not is_synthetic
        and gen2_l18_promoted
        and (arms_summary[cand]["median_app_tps"] / baseline_ref["median_app_tps"]) >= 1.03
    ]

    return {
        "schema": "kv260-gen3-qkv-converter-score-v1",
        "synthetic": is_synthetic,
        "evidence_class": "synthetic" if is_synthetic else ("quiet_physical" if cohort_quiet else "diagnostic_contended_physical"),
        "promotable": bool(promotable_arms),
        "promotable_arms": promotable_arms,
        "promotion_requirement_note": (
            "Gen3 fixes PFL_LAYERS=18 (17 actual FFN layers) across all four arms and omits an interleaved "
            "FFN=0,QKV=0 native-body arm. Promotion over the accepted native-body champion requires quiet "
            "non-synthetic evidence passing the paired +3% gate over fastest in-cohort q0-* AND either Gen2 L18 "
            "promoted over interleaved L0 or a follow-up interleaved FFN=0,QKV=0 control on runtime-gen3."
        ),
        "model_dir": str(model_dir),
        "runs_jsonl_sha256": runs_sha256,
        "manifest_sha256": manifest_sha,
        "receipt_count": 42,
        "timed_count": 32,
        "round_count": 4,
        "factorial_contract": {
            "fixed_requested_ffn_layers": 18,
            "fixed_actual_ffn_layers": 17,
            "qkv_layers_levels": [0, 18],
            "converter_levels": ["scalar", "neon"],
            "design": "4-round balanced Williams Latin square over (q0-scalar, q18-scalar, q0-neon, q18-neon)",
            "coherent_slot_footprint_bytes": {
                "ffn_17_slots": 47443328,
                "qkv_18_slots": 18899712,
                "active_35_slots_total": 66343040,
                "driver_64mib_capacity": 67108864,
            },
        },
        "arms": arms_summary,
        "native_reference": native_ref_block,
        "paired_factorial_contrasts": factorial_contrasts,
        "paired_qkv18_vs_fastest_q0_control": vs_fastest_q0,
        "in_cohort_qkv_rate_gate_pass": qkv_gate_over_fastest_q0,
        "cold_staging": {
            "policy": "Fresh process per trial; all 17 FFN layers and (when qkv=18) all 18 QKV layers stage weights once on first==0 inside timed prefill and must be 0 ns on tail tiles first>0.",
            "khh1_head_warmup_staging_median_ms": (
                float(median(khh_stage_ns_samples)) / 1e6 if khh_stage_ns_samples else None
            ),
            "median_pair_body_cold_stage_ms_by_arm": {
                arm: arms_summary[arm]["median_pair_cold_stage_ms"] for arm in GEN3_ARMS
            },
            "prefill_and_qkv_stage_medians": stage_medians,
        },
        "holdout": {
            "excluded_from_primary_score": True,
            "positions": POSITIONS["holdout"],
            "arms": holdout_untimed,
        },
        "qualification_and_offline_q40_audit": {
            "runs": qualify_summaries,
            "offline_trace_verification": trace_report,
        },
        "noise": {
            "all_42_quiet": all(w["quiet"] for w in noise_windows),
            "all_timed_quiet": all_timed_quiet,
            "cohort_quiet": cohort_quiet,
            "quiet_by_round": quiet_by_round,
            "removed": 0,
            "windows": noise_windows,
        },
        "parent_envelope": envelope,
    }


def add_common_arguments(parser: argparse.ArgumentParser, worktree_root: Path, repo_root: Path) -> None:
    default_gguf = Path(
        os.environ.get(
            "GEMMA_GGUF",
            str(repo_root / "build/kv260-gemma-board/build/local/model.gguf"),
        )
    )
    default_oracle_src = repo_root / "build/kv260-gemma-dma-evolve/gen3-qkv/experiments/kv260-pfl1-prefill-layers"
    default_ollama = worktree_root / "systems/ssd_npu/gemma_board/evidence/ollama.json"
    default_holdout = worktree_root / "systems/ssd_npu/kv260_max_campaign/evidence/replay/holdout.json"
    default_baseline = worktree_root / "systems/ssd_npu/kv260_dma_evolve/baseline/runs.jsonl"

    parser.add_argument("--gguf", type=Path, default=default_gguf, help="Path to pinned local Gemma 3 270M Q8_0 GGUF")
    parser.add_argument(
        "--oracle-source",
        type=Path,
        default=default_oracle_src,
        help="Directory containing installed independent_scores.c, weights.json, and qkv_weights.json",
    )
    parser.add_argument("--ollama-oracle", type=Path, default=default_ollama, help="Path to pinned ollama.json")
    parser.add_argument("--holdout-oracle", type=Path, default=default_holdout, help="Path to pinned holdout.json")
    parser.add_argument(
        "--baseline-runs",
        type=Path,
        default=default_baseline,
        help="Path to accepted 3-worker KHH1 native baseline runs.jsonl",
    )
    parser.add_argument("--out", type=Path, default=None, help="Optional file path to write JSON summary")
    parser.add_argument(
        "--failure-out",
        type=Path,
        default=None,
        help="Optional file path to write structured counterexample JSON on rejection",
    )
    parser.add_argument(
        "--allow-synthetic",
        action="store_true",
        help="Allow synthetic validation captures (stamps synthetic=true, promotable=false)",
    )


def build_parser() -> argparse.ArgumentParser:
    worktree_root = find_worktree_root()
    repo_root = find_repo_root(worktree_root)
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_gen2 = sub.add_parser("gen2", help="Validate and summarize Gen2 (0/1/4/17 actual FFN layer sweep)")
    p_gen2.add_argument("model_dir", type=Path, help="Path to Gen2 model capture directory (e.g. .../board/gen2/model)")
    add_common_arguments(p_gen2, worktree_root, repo_root)

    p_gen3 = sub.add_parser("gen3", help="Validate and summarize Gen3 (QKV 0/18 x scalar/neon sweep)")
    p_gen3.add_argument("model_dir", type=Path, help="Path to Gen3 model capture directory (e.g. .../board/gen3/model)")
    p_gen3.add_argument(
        "--gen2",
        type=Path,
        default=None,
        help="Optional Gen2 model directory from the same board queue for L0/L18 cross-checking",
    )
    add_common_arguments(p_gen3, worktree_root, repo_root)

    p_both = sub.add_parser("both", help="Validate and summarize both Gen2 and Gen3 captures together")
    p_both.add_argument("gen2_model_dir", type=Path, help="Path to Gen2 model capture directory")
    p_both.add_argument("gen3_model_dir", type=Path, help="Path to Gen3 model capture directory")
    add_common_arguments(p_both, worktree_root, repo_root)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    target = ""
    generation = args.command
    try:
        oracles = load_signed_oracles(args.ollama_oracle, args.holdout_oracle)
        baseline_ref = load_baseline_reference(args.baseline_runs)
        if args.command == "gen2":
            target = str(args.model_dir)
            report = analyze_gen2(
                model_dir=args.model_dir,
                gguf_path=args.gguf,
                oracle_source_dir=args.oracle_source,
                oracles=oracles,
                baseline_ref=baseline_ref,
                allow_synthetic=args.allow_synthetic,
            )
        elif args.command == "gen3":
            target = str(args.model_dir)
            gen2_rep = None
            if args.gen2 is not None:
                gen2_rep = analyze_gen2(
                    model_dir=args.gen2,
                    gguf_path=args.gguf,
                    oracle_source_dir=args.oracle_source,
                    oracles=oracles,
                    baseline_ref=baseline_ref,
                    allow_synthetic=args.allow_synthetic,
                )
            report = analyze_gen3(
                model_dir=args.model_dir,
                gguf_path=args.gguf,
                oracle_source_dir=args.oracle_source,
                oracles=oracles,
                baseline_ref=baseline_ref,
                gen2_report=gen2_rep,
                allow_synthetic=args.allow_synthetic,
            )
        else:
            target = f"{args.gen2_model_dir} + {args.gen3_model_dir}"
            gen2_rep = analyze_gen2(
                model_dir=args.gen2_model_dir,
                gguf_path=args.gguf,
                oracle_source_dir=args.oracle_source,
                oracles=oracles,
                baseline_ref=baseline_ref,
                allow_synthetic=args.allow_synthetic,
            )
            gen3_rep = analyze_gen3(
                model_dir=args.gen3_model_dir,
                gguf_path=args.gguf,
                oracle_source_dir=args.oracle_source,
                oracles=oracles,
                baseline_ref=baseline_ref,
                gen2_report=gen2_rep,
                allow_synthetic=args.allow_synthetic,
            )
            report = {
                "schema": "kv260-gen2-gen3-combined-score-v1",
                "synthetic": gen2_rep["synthetic"] or gen3_rep["synthetic"],
                "gen2": gen2_rep,
                "gen3": gen3_rep,
            }
        rendered = json.dumps(report, indent=2, allow_nan=False) + "\n"
        if args.out is not None:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(rendered)
        sys.stdout.write(rendered)
        return 0
    except CohortRejection as exc:
        failure = exc.to_dict(generation=generation, target=target)
        if args.failure_out is not None:
            args.failure_out.parent.mkdir(parents=True, exist_ok=True)
            args.failure_out.write_text(json.dumps(failure, indent=2, allow_nan=False) + "\n")
        sys.stderr.write(f"{generation} cohort rejected [{exc.stage}]: {exc}\n")
        if exc.counterexample:
            sys.stderr.write(json.dumps(exc.counterexample, indent=2, sort_keys=True) + "\n")
        return 1
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError, ArithmeticError, subprocess.CalledProcessError) as exc:
        failure = {
            "status": "rejected",
            "generation": generation,
            "target": target,
            "stage": "exception",
            "reason": f"{type(exc).__name__}: {exc}",
        }
        if args.failure_out is not None:
            args.failure_out.parent.mkdir(parents=True, exist_ok=True)
            args.failure_out.write_text(json.dumps(failure, indent=2, allow_nan=False) + "\n")
        sys.stderr.write(f"{generation} cohort rejected [exception]: {type(exc).__name__}: {exc}\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
