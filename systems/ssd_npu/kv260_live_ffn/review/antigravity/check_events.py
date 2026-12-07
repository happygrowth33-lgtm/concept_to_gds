#!/usr/bin/env python3
"""Strict checker and CLI for raw KHH stderr logs and combo JSONL records."""

import argparse
from collections import defaultdict
import json
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

EXPECTED_PHASES: Tuple[Tuple[str, int], ...] = (
    ("warmup", 1),
    ("prefill", 1),
    ("decode", 15),
)
PHASE_CALLS: Dict[str, int] = dict(EXPECTED_PHASES)
EXPECTED_ROLES = frozenset(("gate", "up"))
VALID_POSITIONS_LAUNCHES: Dict[int, int] = {6: 1, 28: 4}
ROWS_PER_CALL = 262144
BYTES_PER_CALL = 178259296
OUTPUT_COMPARE_KEYS = (
    "prompt_ids",
    "delivered_hex",
    "output_ids",
    "token_ids",
    "generated_ids",
    "tokens",
    "output",
    "text",
    "response",
)


def parse_kv_logs(raw: str, key: str) -> List[Dict[str, Any]]:
    """Parse structured key=value log lines starting with `<key> `."""
    records: List[Dict[str, Any]] = []
    prefix = key + " "
    for line in raw.splitlines():
        if line.startswith(prefix):
            item: Dict[str, Any] = {}
            for entry in line.split()[1:]:
                if "=" not in entry:
                    continue
                k, v = entry.split("=", 1)
                if v.isdecimal():
                    item[k] = int(v)
                elif v.startswith("-") and v[1:].isdecimal():
                    item[k] = int(v)
                else:
                    item[k] = v
            records.append(item)
    return records


def _is_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def check_khh_maps(
    head_dma: Dict[str, Dict[str, Any]],
    head_decision: Dict[str, Dict[str, Any]],
    raw_dma_count: Optional[int] = None,
    raw_hook_count: Optional[int] = None,
) -> Tuple[List[str], Dict[str, Tuple[int, int]]]:
    """Validate KHH DMA and HOOK phase records. Returns (errors, phase->(fallback, calls))."""
    errors: List[str] = []
    fallbacks: Dict[str, Tuple[int, int]] = {}
    expected_phase_set = set(PHASE_CALLS.keys())

    if raw_dma_count is not None and raw_dma_count != len(EXPECTED_PHASES):
        errors.append(
            f"KHH_DMA record count {raw_dma_count} != {len(EXPECTED_PHASES)} (duplicate or missing phases)"
        )
    if raw_hook_count is not None and raw_hook_count != len(EXPECTED_PHASES):
        errors.append(
            f"KHH_HOOK record count {raw_hook_count} != {len(EXPECTED_PHASES)} (duplicate or missing phases)"
        )

    if set(head_dma.keys()) != expected_phase_set:
        errors.append(
            f"KHH_DMA phases {sorted(head_dma.keys())} != {sorted(expected_phase_set)}"
        )
    if set(head_decision.keys()) != expected_phase_set:
        errors.append(
            f"KHH_HOOK phases {sorted(head_decision.keys())} != {sorted(expected_phase_set)}"
        )

    for phase, expected_calls in EXPECTED_PHASES:
        dma = head_dma.get(phase)
        hook = head_decision.get(phase)
        if dma is None or hook is None:
            continue

        # Hook checks (legitimate fallback is allowed as long as certified + fallback == calls)
        h_calls = hook.get("calls")
        h_cert = hook.get("certified")
        h_fb = hook.get("fallback")
        h_err = hook.get("errors")

        if not _is_int(h_calls) or h_calls != expected_calls:
            errors.append(f"KHH_HOOK[{phase}] calls={h_calls!r} != {expected_calls}")
        if not _is_int(h_err) or h_err != 0:
            errors.append(f"KHH_HOOK[{phase}] errors={h_err!r} != 0")
        if not _is_int(h_cert) or h_cert < 0:
            errors.append(f"KHH_HOOK[{phase}] invalid certified={h_cert!r}")
        if not _is_int(h_fb) or h_fb < 0:
            errors.append(f"KHH_HOOK[{phase}] invalid fallback={h_fb!r}")
        if _is_int(h_cert) and _is_int(h_fb) and (h_cert + h_fb != expected_calls):
            errors.append(
                f"KHH_HOOK[{phase}] certified({h_cert}) + fallback({h_fb}) != {expected_calls}"
            )
        if _is_int(h_fb):
            fallbacks[phase] = (h_fb, expected_calls)

        # DMA checks
        d_calls = dma.get("calls")
        d_rows = dma.get("rows")
        d_bytes = dma.get("bytes")
        d_cycles = dma.get("cycles")
        d_ioctl = dma.get("ioctl_ns")
        d_driver = dma.get("driver_ns")
        d_flagged = dma.get("flagged_calls", 0)

        if not _is_int(d_calls) or d_calls != expected_calls:
            errors.append(f"KHH_DMA[{phase}] calls={d_calls!r} != {expected_calls}")
        if not _is_int(d_rows) or d_rows != ROWS_PER_CALL * expected_calls:
            errors.append(
                f"KHH_DMA[{phase}] rows={d_rows!r} != {ROWS_PER_CALL * expected_calls}"
            )
        if not _is_int(d_bytes) or d_bytes != BYTES_PER_CALL * expected_calls:
            errors.append(
                f"KHH_DMA[{phase}] bytes={d_bytes!r} != {BYTES_PER_CALL * expected_calls}"
            )
        if not _is_int(d_cycles) or d_cycles <= 0:
            errors.append(f"KHH_DMA[{phase}] non-positive cycles={d_cycles!r}")
        if not _is_int(d_ioctl) or d_ioctl <= 0:
            errors.append(f"KHH_DMA[{phase}] non-positive ioctl_ns={d_ioctl!r}")
        if not _is_int(d_driver) or d_driver <= 0:
            errors.append(f"KHH_DMA[{phase}] non-positive driver_ns={d_driver!r}")
        if _is_int(d_driver) and _is_int(d_ioctl) and d_driver > d_ioctl:
            errors.append(
                f"KHH_DMA[{phase}] driver_ns({d_driver}) > ioctl_ns({d_ioctl})"
            )
        if not _is_int(d_flagged) or d_flagged != 0:
            errors.append(f"KHH_DMA[{phase}] flagged_calls={d_flagged!r} != 0")

    return errors, fallbacks


def check_khh_stderr(raw: str) -> Tuple[List[str], Dict[str, Tuple[int, int]], Dict[str, Any]]:
    """Parse and validate raw KHH stderr text."""
    dma_list = parse_kv_logs(raw, "KHH_DMA")
    hook_list = parse_kv_logs(raw, "KHH_HOOK")
    head_dma: Dict[str, Dict[str, Any]] = {}
    head_dec: Dict[str, Dict[str, Any]] = {}
    dup_errors: List[str] = []

    for item in dma_list:
        phase = item.get("phase")
        if phase in head_dma:
            dup_errors.append(f"duplicate KHH_DMA phase={phase!r}")
        if isinstance(phase, str):
            head_dma[phase] = item

    for item in hook_list:
        phase = item.get("phase")
        if phase in head_dec:
            dup_errors.append(f"duplicate KHH_HOOK phase={phase!r}")
        if isinstance(phase, str):
            head_dec[phase] = item

    errors, fallbacks = check_khh_maps(
        head_dma,
        head_dec,
        raw_dma_count=len(dma_list),
        raw_hook_count=len(hook_list),
    )
    meta = {
        "khh_dma_phases": len(head_dma),
        "khh_hook_phases": len(head_dec),
        "total_khh_calls": sum(x.get("calls", 0) for x in head_dma.values() if _is_int(x.get("calls"))),
    }
    return dup_errors + errors, fallbacks, meta


def check_fallback_parity(
    fb_a: Dict[str, Tuple[int, int]],
    fb_b: Dict[str, Tuple[int, int]],
    label: str,
) -> List[str]:
    """Check per-phase A/B fallback parity."""
    errors: List[str] = []
    for phase, _ in EXPECTED_PHASES:
        a_val = fb_a.get(phase)
        b_val = fb_b.get(phase)
        if a_val is None or b_val is None:
            errors.append(f"fallback parity[{label}][{phase}]: missing phase data")
        elif a_val[0] != b_val[0]:
            errors.append(
                f"fallback parity[{label}][{phase}]: A={a_val[0]}/{a_val[1]} != B={b_val[0]}/{b_val[1]}"
            )
    return errors


def _derive_positions(rec: Dict[str, Any]) -> Tuple[Optional[int], List[str]]:
    """Derive token position count from actual IDs or record fields."""
    errors: List[str] = []
    candidates: List[Tuple[str, int]] = []

    for id_key in ("input_ids", "prompt_ids", "prompt_token_ids"):
        val = rec.get(id_key)
        if isinstance(val, list) and val:
            candidates.append((f"len({id_key})", len(val)))

    for pos_key in ("positions", "prompt_positions", "n_positions", "n"):
        val = rec.get(pos_key)
        if _is_int(val):
            candidates.append((pos_key, val))

    pfl_native = rec.get("pfl_native") or []
    for item in pfl_native:
        if isinstance(item, dict) and _is_int(item.get("positions")):
            candidates.append(("pfl_native.positions", item["positions"]))

    pfl_apply = rec.get("pfl_apply") or []
    for item in pfl_apply:
        if isinstance(item, dict):
            if _is_int(item.get("positions")):
                candidates.append(("pfl_apply.positions", item["positions"]))
            if _is_int(item.get("returned")) and item["returned"] > 0 and item["returned"] % 2048 == 0:
                candidates.append(("pfl_apply.returned/2048", item["returned"] // 2048))

    pfl_launch = rec.get("pfl_launch") or []
    if pfl_launch and all(
        isinstance(x, dict) and _is_int(x.get("batch")) for x in pfl_launch
    ):
        candidates.append(("sum(pfl_launch.batch)", sum(x["batch"] for x in pfl_launch)))

    if not candidates:
        return None, ["unable to derive positions n from record"]

    # Prefer explicit ID length or positions field if present, else first candidate
    n = candidates[0][1]
    distinct_vals = {v for _, v in candidates}
    if len(distinct_vals) > 1:
        detail = ", ".join(f"{src}={val}" for src, val in candidates)
        errors.append(f"inconsistent derived positions: {detail}")
    return n, errors


def _record_prompt_id(rec: Dict[str, Any]) -> str:
    for key in ("prompt_id", "prompt", "id", "case_id"):
        if key in rec and rec[key] is not None:
            return str(rec[key])
    return "<unknown>"


def check_combo_record(
    rec: Dict[str, Any], index: int
) -> Tuple[List[str], Dict[str, Tuple[int, int]], Dict[str, Any]]:
    """Validate a single combo JSONL record."""
    errors: List[str] = []
    arm = rec.get("arm")
    prompt_id = _record_prompt_id(rec)
    rnd = rec.get("round")
    verify = bool(rec.get("verified", False))

    if arm not in ("head", "prefill"):
        errors.append("missing or invalid 'arm'")

    # Validate KHH section (either pre-parsed maps or raw stderr)
    if isinstance(rec.get("head_dma"), dict) and isinstance(rec.get("head_decision"), dict):
        khh_errs, fallbacks = check_khh_maps(rec["head_dma"], rec["head_decision"])
        errors.extend(khh_errs)
    elif isinstance(rec.get("stderr"), str):
        khh_errs, fallbacks, _ = check_khh_stderr(rec["stderr"])
        errors.extend(khh_errs)
    else:
        fallbacks = {}
        errors.append("missing KHH data (head_dma/head_decision or stderr)")

    n, pos_errs = _derive_positions(rec)
    errors.extend(pos_errs)
    expected_n = {"short": 6, "storage": 28}.get(prompt_id)
    if not isinstance(rec.get("prompt_ids"), list) or not _is_int(n) or not 2 <= n <= 128 or (expected_n is not None and n != expected_n):
        errors.append(
            f"positions n={n!r} not in allowed {sorted(VALID_POSITIONS_LAUNCHES.keys())}"
        )

    launches = rec.get("pfl_launch")
    apply = rec.get("pfl_apply")
    native = rec.get("pfl_native")
    if not isinstance(launches, list) or not isinstance(apply, list) or not isinstance(native, list):
        errors.append("pfl_launch, pfl_apply, and pfl_native must be lists")
        launches = launches if isinstance(launches, list) else []
        apply = apply if isinstance(apply, list) else []
        native = native if isinstance(native, list) else []

    if arm == "prefill":
        if native:
            errors.append(f"prefill arm must have 0 pfl_native entries, got {len(native)}")

        if _is_int(n) and 2 <= n <= 128:
            expected_launches = (n + 7) // 8
            if len(launches) != expected_launches:
                errors.append(
                    f"prefill arm with n={n} requires {expected_launches} launches, got {len(launches)}"
                )
            firsts = [x.get("first") for x in launches if isinstance(x, dict)]
            expected_firsts = list(range(0, n, 8))
            if firsts != expected_firsts:
                errors.append(
                    f"wrong launch sequence: {firsts} != {expected_firsts}"
                )

            for i, x in enumerate(launches):
                if not isinstance(x, dict) or not _is_int(x.get("first")):
                    errors.append(f"launch[{i}] malformed")
                    continue
                b = min(8, n - x["first"])
                if x.get("backend") != "physical":
                    errors.append(f"launch[{i}] backend={x.get('backend')!r} != 'physical'")
                geom = (
                    x.get("batch"),
                    x.get("rows"),
                    x.get("outputs"),
                    x.get("checked"),
                    x.get("flags"),
                )
                expected_geom = (b, 4096, 4096 * b, 4096 * b if verify else 0, 0)
                if geom != expected_geom:
                    errors.append(
                        f"launch[{i}] geometry/qualification {geom} != {expected_geom}"
                    )
                mmio = (
                    x.get("bytes"),
                    x.get("act_beats"),
                    x.get("weight_beats"),
                    x.get("result_bytes"),
                    x.get("result_words"),
                )
                expected_mmio = (
                    b * 688 + 4096 * 680,
                    b * 43,
                    4096 * 680 // 16,
                    b * 4096 * 8,
                    b * 4096 * 2,
                )
                if mmio != expected_mmio:
                    errors.append(f"launch[{i}] MMIO/DMA {mmio} != {expected_mmio}")

                cycles = x.get("cycles")
                dev_ns = x.get("device_ns")
                ret_ns = x.get("return_ns")
                kern_ns = x.get("kernel_ns")
                ioctl_ns = x.get("ioctl_ns")
                sub_ns = x.get("submit_ns")
                if not (
                    _is_int(cycles)
                    and cycles > 0
                    and _is_int(dev_ns)
                    and dev_ns > 0
                    and _is_int(ret_ns)
                    and ret_ns > 0
                    and _is_int(kern_ns)
                    and _is_int(ioctl_ns)
                    and _is_int(sub_ns)
                    and 0 < kern_ns <= ioctl_ns <= sub_ns
                ):
                    errors.append(
                        f"launch[{i}] invalid timing window "
                        f"(cycles={cycles}, device_ns={dev_ns}, return_ns={ret_ns}, "
                        f"kernel_ns={kern_ns}, ioctl_ns={ioctl_ns}, submit_ns={sub_ns})"
                    )

        # Apply checks (2 roles, exact returned count and positions)
        apply_roles = {x.get("role") for x in apply if isinstance(x, dict)}
        if len(apply) != 2 or apply_roles != EXPECTED_ROLES:
            errors.append(
                f"prefill arm requires 2 applied roles {sorted(EXPECTED_ROLES)}, got len={len(apply)} roles={sorted(str(r) for r in apply_roles)}"
            )
        if [x.get("same_pair") for x in apply if isinstance(x, dict)] != [0, 1]:
            errors.append("invalid gate/up pair lifecycle")
        for i, x in enumerate(apply):
            if not isinstance(x, dict):
                errors.append(f"pfl_apply[{i}] malformed")
                continue
            if x.get("native_skipped") != 1:
                errors.append(f"pfl_apply[{i}] native_skipped={x.get('native_skipped')!r} != 1")
            if n is not None:
                if x.get("returned") != 2048 * n:
                    errors.append(
                        f"pfl_apply[{i}] wrong apply returned={x.get('returned')!r} != {2048 * n} (positions={n})"
                    )
                if x.get("positions") != n:
                    errors.append(
                        f"pfl_apply[{i}] wrong apply positions={x.get('positions')!r} != {n}"
                    )
    else:
        # Native / KHH-only baseline arm
        if launches:
            errors.append(f"native arm must have 0 launches, got {len(launches)}")
        if apply:
            errors.append(f"native arm must have 0 pfl_apply entries, got {len(apply)}")
        native_roles = {x.get("role") for x in native if isinstance(x, dict)}
        if len(native) != 2 or native_roles != EXPECTED_ROLES:
            errors.append(
                f"native arm requires 2 native roles {sorted(EXPECTED_ROLES)}, got len={len(native)} roles={sorted(str(r) for r in native_roles)}"
            )
        for i, x in enumerate(native):
            if not isinstance(x, dict):
                errors.append(f"pfl_native[{i}] malformed")
                continue
            if x.get("native_skipped") != 0:
                errors.append(
                    f"pfl_native[{i}] native_skipped={x.get('native_skipped')!r} != 0"
                )
            if n is not None and x.get("positions") != n:
                errors.append(
                    f"pfl_native[{i}] positions={x.get('positions')!r} != {n}"
                )

    info = {
        "index": index,
        "arm": arm,
        "prompt": prompt_id,
        "round": rnd,
        "positions": n,
        "launches": len(launches),
        "apply_roles": sorted(str(x.get("role")) for x in apply if isinstance(x, dict)),
        "native_roles": sorted(str(x.get("role")) for x in native if isinstance(x, dict)),
        "same_pair": rec.get("same_pair"),
        "exact": rec.get("exact"),
    }
    return errors, fallbacks, info


def _format_fallbacks(fallbacks: Dict[str, Tuple[int, int]]) -> str:
    if not fallbacks:
        return "none"
    return " ".join(
        f"{phase}={fallbacks[phase][0]}/{fallbacks[phase][1]}"
        for phase, _ in EXPECTED_PHASES
        if phase in fallbacks
    )


def _check_pair_equivalence(
    rec_a: Dict[str, Any],
    info_a: Dict[str, Any],
    rec_b: Dict[str, Any],
    info_b: Dict[str, Any],
) -> List[str]:
    """Detect false same_pair by verifying actual pair equivalence."""
    mismatches: List[str] = []
    if info_a["positions"] != info_b["positions"]:
        mismatches.append(
            f"positions {info_a['positions']} != {info_b['positions']}"
        )
    for key in OUTPUT_COMPARE_KEYS:
        if key in rec_a or key in rec_b:
            if rec_a.get(key) != rec_b.get(key):
                mismatches.append(f"{key} mismatch")
    if rec_a.get("exact") is False or rec_b.get("exact") is False:
        mismatches.append("exact=False")
    return mismatches


def run_khh_cli(paths: Sequence[str], fallback_parity: bool) -> int:
    any_error = False
    parsed_fallbacks: List[Tuple[str, Dict[str, Tuple[int, int]]]] = []

    for path_str in paths:
        raw = sys.stdin.read() if path_str == "-" else Path(path_str).read_text(encoding="utf-8")
        errors, fallbacks, meta = check_khh_stderr(raw)
        parsed_fallbacks.append((path_str, fallbacks))
        status = "PASS" if not errors else "FAIL"
        if errors:
            any_error = True
        print(
            f"[{status}] record={path_str} "
            f"fallback=[{_format_fallbacks(fallbacks)}] "
            f"commands=[khh_dma_phases={meta['khh_dma_phases']} khh_hook_phases={meta['khh_hook_phases']} calls={meta['total_khh_calls']}]"
        )
        for err in errors:
            print(f"  ERROR: {err}")

    if fallback_parity:
        if len(parsed_fallbacks) != 2:
            print("  ERROR: --fallback-parity for khh requires exactly 2 input files (A and B)")
            any_error = True
        else:
            p_errs = check_fallback_parity(
                parsed_fallbacks[0][1],
                parsed_fallbacks[1][1],
                f"{parsed_fallbacks[0][0]} vs {parsed_fallbacks[1][0]}",
            )
            if p_errs:
                any_error = True
                for err in p_errs:
                    print(f"  ERROR: {err}")

    return 1 if any_error else 0


def run_combo_cli(path_str: str, fallback_parity: bool) -> int:
    raw = sys.stdin.read() if path_str == "-" else Path(path_str).read_text(encoding="utf-8")
    lines = [ln for ln in raw.splitlines() if ln.strip()]
    if not lines:
        print("[FAIL] empty combo JSONL input")
        return 1

    any_error = False
    records: List[Dict[str, Any]] = []
    infos: List[Dict[str, Any]] = []
    all_fallbacks: List[Dict[str, Tuple[int, int]]] = []
    seen_positions: set = set()
    prompt_positions: Dict[str, set] = defaultdict(set)
    pairs: Dict[Tuple[str, Any], Dict[str, int]] = defaultdict(dict)

    for idx, line in enumerate(lines, start=1):
        try:
            rec = json.loads(line)
        except json.JSONDecodeError as exc:
            any_error = True
            print(f"[FAIL] record=#{idx} json decode error: {exc}")
            continue
        if not isinstance(rec, dict):
            any_error = True
            print(f"[FAIL] record=#{idx} JSON line is not an object")
            continue

        errors, fallbacks, info = check_combo_record(rec, idx)
        records.append(rec)
        infos.append(info)
        all_fallbacks.append(fallbacks)

        if info["positions"] is not None:
            seen_positions.add(info["positions"])
            prompt_positions[info["prompt"]].add(info["positions"])

        arm_bucket = "prefill" if info["arm"] == "prefill" else "native"
        pair_key = (info["prompt"], info["round"])
        if rec.get("verified") is True:
            pass  # Qualification has no matched native timing arm.
        elif arm_bucket in pairs[pair_key]:
            errors.append(f"duplicate {arm_bucket} record for pair {pair_key}")
        else:
            pairs[pair_key][arm_bucket] = len(records) - 1

        status = "PASS" if not errors else "FAIL"
        if errors:
            any_error = True

        cmd_summary = (
            f"arm={info['arm']} prompt={info['prompt']} round={info['round']} "
            f"pos={info['positions']} launches={info['launches']} "
            f"apply={','.join(info['apply_roles']) or 'none'} "
            f"native={','.join(info['native_roles']) or 'none'}"
        )
        print(
            f"[{status}] record=#{idx} "
            f"fallback=[{_format_fallbacks(fallbacks)}] "
            f"commands=[{cmd_summary}]"
        )
        for err in errors:
            print(f"  ERROR: {err}")

    # Dataset-level checks: require both 6 and 28 positions, derive holdout from actual IDs
    dataset_errors: List[str] = []
    for req_pos in sorted(VALID_POSITIONS_LAUNCHES.keys()):
        if req_pos not in seen_positions:
            dataset_errors.append(
                f"dataset missing required position count {req_pos} (seen: {sorted(seen_positions)})"
            )

    # Derive holdout/prompt-ID mapping directly from actual IDs
    holdout_ids = sorted(
        pid for pid in prompt_positions if "holdout" in pid.lower()
    )
    derived_ids = sorted(prompt_positions.keys())
    for pid, pos_set in sorted(prompt_positions.items()):
        if len(pos_set) > 1:
            dataset_errors.append(
                f"prompt id {pid!r} has inconsistent positions across records: {sorted(pos_set)}"
            )

    # Pair-level checks: pairing, false same_pair detection, optional fallback parity
    for pair_key, arms in sorted(pairs.items(), key=lambda kv: (str(kv[0][0]), str(kv[0][1]))):
        if "prefill" not in arms or "native" not in arms:
            dataset_errors.append(
                f"incomplete A/B pair {pair_key}: present arms={sorted(arms.keys())}"
            )
            continue

        idx_p = arms["prefill"]
        idx_n = arms["native"]
        rec_p, info_p, fb_p = records[idx_p], infos[idx_p], all_fallbacks[idx_p]
        rec_n, info_n, fb_n = records[idx_n], infos[idx_n], all_fallbacks[idx_n]

        mismatches = _check_pair_equivalence(rec_p, info_p, rec_n, info_n)
        claimed_same = (rec_p.get("same_pair") is True) or (rec_n.get("same_pair") is True)
        claimed_diff = (rec_p.get("same_pair") is False) or (rec_n.get("same_pair") is False)

        if claimed_same and mismatches:
            dataset_errors.append(
                f"false same_pair for {pair_key}: claimed same_pair=True but found {', '.join(mismatches)}"
            )
        elif claimed_diff:
            dataset_errors.append(f"same_pair=False reported for {pair_key}")
        elif mismatches:
            dataset_errors.append(
                f"pair {pair_key} mismatch: {', '.join(mismatches)}"
            )

        if fallback_parity:
            dataset_errors.extend(
                check_fallback_parity(fb_p, fb_n, f"{pair_key[0]}:r{pair_key[1]}")
            )

    if dataset_errors:
        any_error = True
        print("[FAIL] dataset/pair checks:")
        for err in dataset_errors:
            print(f"  ERROR: {err}")
    else:
        print(
            f"[PASS] dataset/pair checks: ids={len(derived_ids)} "
            f"holdout_ids={holdout_ids or 'none'} positions={sorted(seen_positions)} pairs={len(pairs)}"
        )

    return 1 if any_error else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Strict checker for raw KHH stderr logs and combo JSONL."
    )
    sub = parser.add_subparsers(dest="mode", required=True)

    p_khh = sub.add_parser("khh", help="Check one or two raw KHH stderr log files (use '-' for stdin).")
    p_khh.add_argument("files", nargs="+", help="Path(s) to raw KHH stderr log file(s), or '-'.")
    p_khh.add_argument(
        "--fallback-parity",
        action="store_true",
        help="Require per-phase A/B fallback parity across two KHH stderr files.",
    )

    p_combo = sub.add_parser("combo", help="Check a combo JSONL file (use '-' for stdin).")
    p_combo.add_argument("file", help="Path to combo JSONL file, or '-'.")
    p_combo.add_argument(
        "--fallback-parity",
        action="store_true",
        help="Require per-phase A/B fallback parity between paired prefill/native arms.",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.mode == "khh":
        return run_khh_cli(args.files, args.fallback_parity)
    if args.mode == "combo":
        return run_combo_cli(args.file, args.fallback_parity)
    return 2


if __name__ == "__main__":
    sys.exit(main())
