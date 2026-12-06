#!/usr/bin/env python3
"""Record native usage for a single read-only provider call."""
import argparse
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import uuid


TOKEN_FIELDS = ("input_tokens", "cached_input_tokens", "cache_write_input_tokens",
                "output_tokens", "reasoning_output_tokens", "total_tokens")
COST_FIELDS = ("provider_reported_usd", "rate_estimate_usd", "subscription_allocation_usd", "billed_usd")


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def atomic_write(path, record):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf-8") as f:
        tmp = Path(f.name)
        try:
            json.dump(record, f, indent=2, allow_nan=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def number(value):
    return type(value) in (int, float) and value >= 0 and math.isfinite(value)


def tokens(data, key):
    value = data.get(key)
    return value if type(value) is int and value >= 0 else None


def empty_metrics(model):
    return {"model": model, "model_source": "requested" if model else None,
            "usage": dict.fromkeys(TOKEN_FIELDS), "cost": dict.fromkeys(COST_FIELDS),
            "usage_source": None, "provider_error": False}


def new_record(run_id, purpose, provider, requested_model=None):
    return {"schema_version": 1, "run_id": run_id, "purpose": purpose, "provider": provider,
            "started_at": utc_now(), "finished_at": None, "status": "running", "elapsed_s": None,
            **empty_metrics(requested_model)}


def parse_output(provider, raw, requested_model=None):
    """Parse a provider result object or a stream of native NDJSON events."""
    result = empty_metrics(requested_model)
    try:
        data = json.loads(raw)
        events = data if isinstance(data, list) else [data]
    except ValueError:
        events = []
        for line in raw.splitlines():
            try:
                events.append(json.loads(line))
            except ValueError:
                continue
    events = [e for e in events if isinstance(e, dict)]
    for event in events:
        if event.get("is_error") or event.get("status") == "ERROR" or event.get("type") in ("error", "turn.failed"):
            result["provider_error"] = True
        if isinstance(event.get("model"), str):
            result.update(model=event["model"], model_source="reported")
    if provider == "codex":
        summaries = [e for e in events if e.get("type") == "turn.completed"]
        # This wrapper submits one prompt per process. Ambiguous multi-turn
        # aggregation must not overstate usage if the CLI changes semantics.
        if len(summaries) != 1:
            return result
        summary = summaries[0]
    else:
        matches = [e for e in events if "usage" in e]
        if not matches:
            return result
        summary = matches[-1]
    raw_usage = summary.get("usage")
    if not isinstance(raw_usage, dict):
        return result
    u = result["usage"]
    if provider == "claude":
        models = summary.get("modelUsage", {})
        if isinstance(models, dict) and models:
            result.update(model=", ".join(sorted(models)), model_source="reported")
        reported = summary.get("total_cost_usd")
        if number(reported):
            result["cost"]["provider_reported_usd"] = reported
        u["cache_write_input_tokens"] = tokens(raw_usage, "cache_creation_input_tokens")
        u["cached_input_tokens"] = tokens(raw_usage, "cache_read_input_tokens")
        parts = (tokens(raw_usage, "input_tokens"), u["cache_write_input_tokens"], u["cached_input_tokens"])
        u["input_tokens"] = sum(parts) if None not in parts else None
        details = raw_usage.get("output_tokens_details") or {}
        if isinstance(details, dict):
            u["reasoning_output_tokens"] = tokens(details, "thinking_tokens")
    else:
        u["input_tokens"] = tokens(raw_usage, "input_tokens")
        if provider == "codex":
            u["cache_write_input_tokens"] = tokens(raw_usage, "cache_write_input_tokens")
            u["cached_input_tokens"] = tokens(raw_usage, "cached_input_tokens")
            u["reasoning_output_tokens"] = tokens(raw_usage, "reasoning_output_tokens")
        elif provider == "agy":
            u["cached_input_tokens"] = tokens(raw_usage, "cache_read_tokens")
            u["reasoning_output_tokens"] = tokens(raw_usage, "thinking_tokens")
        else:
            raise ValueError("unsupported provider")
    u["output_tokens"] = tokens(raw_usage, "output_tokens")
    u["total_tokens"] = tokens(raw_usage, "total_tokens")
    if u["total_tokens"] is None and u["input_tokens"] is not None and u["output_tokens"] is not None:
        u["total_tokens"] = u["input_tokens"] + u["output_tokens"]
    # AGY timeout envelopes can contain a placeholder all-zero usage object.
    if result["provider_error"] and not any(u.values()):
        result["usage"] = dict.fromkeys(TOKEN_FIELDS)
    elif any(v is not None for v in u.values()):
        result["usage_source"] = "provider_report"
    return result


def apply_cost(record, rates=None, allocation=None):
    """Optional normalized list-price estimate using a caller-supplied rate card."""
    if allocation is not None:
        if not number(allocation):
            raise ValueError("allocation must be finite and non-negative")
        record["cost"]["subscription_allocation_usd"] = allocation
    if not rates:
        return
    if (rates["provider"], rates["model"]) != (record["provider"], record["model"]):
        raise ValueError("rate card needs an exact provider/model match")
    keys = ("input", "cached_input", "cache_write", "output")
    prices = {key: rates["usd_per_million"][key] for key in keys}
    if not all(number(v) for v in prices.values()) or not isinstance(rates["id"], str) or not rates["id"].strip():
        raise ValueError("invalid rate card")
    record["rate_card"] = {"id": rates["id"], "usd_per_million": prices}
    u = record["usage"]
    base, out = u["input_tokens"], u["output_tokens"]
    if base is None or out is None:
        return
    cached, written = u["cached_input_tokens"], u["cache_write_input_tokens"]
    if ((cached is None and prices["cached_input"] != prices["input"]) or
            (written is None and prices["cache_write"] != prices["input"])):
        return
    cached, written = cached or 0, written or 0
    plain = base - cached - written
    # Refuse inconsistent/cache-overlapping data or an unfamiliar total.
    if plain < 0 or u["total_tokens"] != base + out:
        return
    record["cost"]["rate_estimate_usd"] = sum(
        n * prices[key] for n, key in zip((plain, cached, written, out), keys)
    ) / 1_000_000


def cli(provider, model, prompt, timeout):
    select = ["--model", model] if model else []
    if provider == "claude":
        return ["claude", "-p", "--tools", "", "--strict-mcp-config", "--disable-slash-commands",
                "--output-format", "json", *select], prompt
    if provider == "codex":
        return ["codex", "-a", "never", "exec", "--json", "--ephemeral", "--skip-git-repo-check",
                "--sandbox", "read-only", *select, "-"], prompt
    return ["agy", "--sandbox", "--mode", "plan", "--output-format", "json",
            "--print-timeout", f"{timeout}s", *select, "--print", prompt], None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--provider", required=True, choices=["claude", "codex", "agy"])
    parser.add_argument("--model")
    parser.add_argument("--purpose", choices=["instrumentation", "experiment"], required=True)
    parser.add_argument("--timeout", type=int, default=90)
    parser.add_argument("--rates", type=Path, help="optional exact-model USD rate card")
    parser.add_argument("--allocation-usd", type=float, help="user-assigned subscription cost for this call")
    args = parser.parse_args()
    if not 1 <= args.timeout <= 3600:
        parser.error("timeout must be between 1 and 3600 seconds")
    if args.allocation_usd is not None and not number(args.allocation_usd):
        parser.error("allocation must be finite and non-negative")
    rates = json.loads(args.rates.read_text()) if args.rates else None
    prompt = sys.stdin.read().strip()
    if not prompt:
        parser.error("provide the prompt on stdin")
    run_id = uuid.uuid4().hex
    path = args.root.resolve() / "meter" / run_id / "metrics.json"
    record = new_record(run_id, args.purpose, args.provider, args.model)
    atomic_write(path, record)
    print(path, flush=True)
    command, input_text = cli(args.provider, args.model, prompt, args.timeout)
    started = time.monotonic()
    stdout = ""
    try:
        with tempfile.TemporaryDirectory(prefix="kv-meter-") as isolated:
            proc = subprocess.Popen(command, cwd=isolated, start_new_session=True, text=True,
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            try:
                stdout, _ = proc.communicate(input_text, timeout=args.timeout)
                record["status"] = "completed" if proc.returncode == 0 else "failed"
            except (subprocess.TimeoutExpired, KeyboardInterrupt) as exc:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                stdout, _ = proc.communicate()
                record["status"] = "timeout" if isinstance(exc, subprocess.TimeoutExpired) else "interrupted"
            record["exit_code"] = proc.returncode
    except OSError as exc:
        record.update(status="failed", error_type=type(exc).__name__)
    finally:
        record.update(elapsed_s=round(time.monotonic()-started, 3), finished_at=utc_now())
        record.update(parse_output(args.provider, stdout, args.model))
        if record["status"] == "completed" and record["provider_error"]:
            record["status"] = "failed"
        try:
            apply_cost(record, rates, args.allocation_usd)
        except (KeyError, TypeError, ValueError) as exc:
            record["cost_error"] = str(exc)
        atomic_write(path, record)
    return 0 if record["status"] == "completed" and not record.get("cost_error") else 1


if __name__ == "__main__":
    raise SystemExit(main())
