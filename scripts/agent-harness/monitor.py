#!/usr/bin/env python3
"""Read-only live dashboard over a local KV design experiment."""
import argparse
from datetime import datetime, timezone
from functools import partial
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
SHA1 = re.compile(r"[0-9a-f]{40}")
SHA256 = re.compile(r"[0-9a-f]{64}")
FIXTURE = "designs/kv_npu_sram/fpga/kv260/acceptance.txt"


def digest(value, pattern):
    return isinstance(value, str) and bool(pattern.fullmatch(value))


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def local_file(root, path):
    return path.resolve().is_relative_to(root) and path.is_file()


def read_record(root, path):
    if not local_file(root, path) or path.stat().st_size > 2_000_000:
        raise ValueError("missing or oversized record")
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")
    return data


def time_label(path):
    return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")


def qualification(record):
    parent, candidate = record["parent"], record["candidate"]
    cycles = record["gemma_cycles"]
    total = record["total_cycles"]
    fixture = record["inputs_sha256"][FIXTURE]
    if not (digest(parent, SHA1) and digest(candidate, SHA1) and digest(fixture, SHA256)
            and isinstance(cycles, dict) and len(cycles) == 36
            and all(k.startswith("gemma_") and type(v) is int and v > 0 for k, v in cycles.items())
            and type(total) is int and total == sum(cycles.values())):
        raise ValueError("invalid qualification metrics")
    return dict(parent=parent, candidate=candidate, fixture=fixture,
                cases=sorted(cycles), total=total)


def board_measurement(root, path):
    data = read_record(root, path)
    if not (data["board"] == "KV260" and data["model"] == "Gemma 3 270M"
            and data["boundary"] == "prompt_to_final_delivery" and data["exact_tokens_pass"] is True
            and data["execution"] in ("cpu", "cpu+pl")
            and type(data["output_tokens"]) is int and data["output_tokens"] > 0
            and number(data["elapsed_s"]) and data["elapsed_s"] > 0
            and digest(data["candidate"], SHA1) and digest(data["contract_sha256"], SHA256)
            and digest(data["evidence_sha256"], SHA256)):
        raise ValueError("invalid board measurement")
    if data["execution"] == "cpu+pl" and not digest(data.get("bitstream_sha256"), SHA256):
        raise ValueError("missing bitstream identity")
    log = path.with_suffix(".log")
    if not local_file(root, log):
        raise ValueError("missing board evidence")
    with log.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != data["evidence_sha256"]:
            raise ValueError("board log digest mismatch")
    measured = datetime.fromisoformat(data["measured_at"])
    if measured.tzinfo is None:
        raise ValueError("timestamp needs timezone")
    return dict(run=path.stem, candidate=data["candidate"], execution=data["execution"],
                contract=data["contract_sha256"], tokens=data["output_tokens"], seconds=data["elapsed_s"],
                time=measured.astimezone(timezone.utc).isoformat(timespec="seconds"),
                rate=data["output_tokens"] / data["elapsed_s"])


def model_matrix(observations):
    """Group measurements by provider, model and purpose, tracking coverage per column."""
    groups = {}
    previous = {}
    fields = ("total_tokens", "provider_reported_usd", "rate_estimate_usd",
              "subscription_allocation_usd", "billed_usd")
    for row in sorted(observations, key=lambda r: r["time"]):
        key = (row["provider"], row["model"], row["purpose"])
        if key not in groups:
            groups[key] = dict(provider=key[0], model=key[1], purpose=key[2], runs=0,
                               totals={f: [0, 0] for f in fields}, latest_rtl=None, latest_board=None)
        group = groups[key]
        group["runs"] += 1
        group["last_time"] = row["time"]
        for field in fields:
            if number(row.get(field)):
                group["totals"][field][0] += row[field]
                group["totals"][field][1] += 1
        for metric in ("rtl", "board", "total_tokens", "elapsed_s", "provider_reported_usd", "billed_usd"):
            row[metric + "_change"] = None
            value = row.get(metric)
            cohort = row.get(metric + "_cohort")
            if number(value):
                if metric in ("rtl", "board"):
                    group["latest_" + metric] = value
                compare = (*key, metric, cohort)
                # A missing model or round cannot establish a model-over-round comparison.
                if key[1] and row.get("round") and cohort:
                    earlier = previous.get(compare)
                    if earlier and row["round"] != earlier[0] and row["time"] > earlier[2]:
                        row[metric + "_change"] = value - earlier[1]
                    previous[compare] = (row["round"], value, row["time"])
    return list(groups.values())


def snapshot(root):
    errors, roles, board, events = [], [], [], []
    observed, linked_roles = [], set()
    qualifications = {}
    error_types = (KeyError, TypeError, ValueError, OSError, OverflowError)
    baseline = None
    base = root / "publish/build/baseline-score/verified.json"
    if base.exists():
        try:
            baseline = qualification(read_record(root, base))
            if baseline["parent"] != baseline["candidate"]:
                raise ValueError("baseline points to a different candidate")
            events.append([time_label(base), "Baseline RTL qualified", baseline["candidate"]])
        except error_types:
            baseline = None
            errors.append(str(base.relative_to(root)))
    for home in sorted(root.glob("role-*")):
        if not home.is_dir() or not home.resolve().is_relative_to(root):
            continue
        role = home.name.removeprefix("role-")
        row = dict(role=role, status="Awaiting result", elapsed=None, candidate=None, cycles=None, delta=None)
        path = home / "result.json"
        if path.exists():
            try:
                data = read_record(root, path)
                row["time"] = time_label(path)
                if data["provider"] != role or not number(data["elapsed_s"]) or data["elapsed_s"] < 0:
                    raise ValueError("invalid trial")
                row["elapsed"] = data["elapsed_s"]
                state = data["status"]
                if state == "rtl_pass":
                    q = qualification(read_record(root, home / "qualification/verified.json"))
                    if (q["parent"], q["candidate"], q["total"]) != (data["parent"], data["candidate"], data["cycles"]) or data["functional_cases"] != 50:
                        raise ValueError("trial and qualifier disagree")
                    qualifications[q["candidate"], q["parent"]] = q
                    row.update(status="RTL passed", candidate=q["candidate"], cycles=q["total"])
                    if baseline and all(baseline[k] == q[k] for k in ("parent", "fixture", "cases")):
                        row["delta"] = (baseline["total"] - q["total"]) * 100 / baseline["total"]
                elif state == "incomplete":
                    row["status"] = "Incomplete"
                elif state == "qualification_failed":
                    row["status"] = "Qualification failed"
                else:
                    raise ValueError("unknown outcome")
                events.append([time_label(path), role + " · " + row["status"], row["candidate"]])
            except error_types:
                row["status"] = "Evidence pending"
                errors.append(str(path.relative_to(root)))
        roles.append(row)
    for path in sorted((root / "board-runs").glob("*.json")):
        try:
            run = board_measurement(root, path)
            board.append(run)
            events.append([run["time"], run["run"] + " · Board measurement", run["candidate"]])
        except error_types:
            errors.append(str(path.relative_to(root)))
    hardware = None
    gds_path = root / "publish/build/experiment-gds/verified.json"
    if gds_path.exists():
        try:
            data = read_record(root, gds_path)
            checked = qualification(data)
            physical = data["gds"]["physical"]
            if data["target"] != "gds" or not digest(data["gds"]["gds_sha256"], SHA256):
                raise ValueError("invalid GDS identity")
            keys = ("setup_slack_ns", "hold_slack_ns", "instance_area_um2",
                    "estimated_power_uw", "router_violations")
            if not all(number(physical[k]) for k in keys):
                raise ValueError("missing physical metrics")
            hardware = {k: physical[k] for k in keys}
            hardware.update(candidate=checked["candidate"], gds_sha256=data["gds"]["gds_sha256"],
                            rtl_cycles=checked["total"], elapsed_s=None)
            tool_log = gds_path.parent / "campaign/closure/design/check.metrics.json"
            if tool_log.exists():
                timing = read_record(root, tool_log)
                if timing.get("exit_code") == 0 and number(timing.get("elapsed_seconds")):
                    hardware["elapsed_s"] = timing["elapsed_seconds"]
            events.append([time_label(gds_path), "GDS qualified", checked["candidate"]])
        except error_types:
            errors.append(str(gds_path.relative_to(root)))

    for verified in (root / "qualifications").glob("*/verified.json"):
        try:
            q = qualification(read_record(root, verified))
            qualifications[q["candidate"], q["parent"]] = q
        except error_types:
            errors.append(str(verified.relative_to(root)))
    meter = []
    paths = set(root.glob("meter/*/metrics.json")) | set(root.glob("telemetry/*/metrics.json"))
    for path in sorted(paths):
        try:
            data = read_record(root, path)
            if data["schema_version"] != 1:
                raise ValueError("unknown metering schema")
            row = {key: data.get(key) for key in ("run_id", "purpose", "provider", "model", "status", "started_at", "finished_at")}
            row["elapsed_s"] = data.get("elapsed_s") if number(data.get("elapsed_s")) else None
            for group, fields in (
                ("usage", ("input_tokens","cached_input_tokens","cache_write_input_tokens","output_tokens","reasoning_output_tokens","total_tokens")),
                ("cost", ("provider_reported_usd","rate_estimate_usd","subscription_allocation_usd","billed_usd")),
            ):
                values = data.get(group) or {}
                row.update({key: values.get(key) if number(values.get(key)) else None for key in fields})
            if not isinstance(row["provider"], str) or not isinstance(row["run_id"], str):
                raise ValueError("invalid provider run")
            if row["model"] is not None and not isinstance(row["model"], str):
                raise ValueError("invalid model")
            meter.append(row)
            obs = dict(row, time=row.get("finished_at") or row.get("started_at") or time_label(path),
                       round=None, harness=None, candidate=None, rtl=None, board=None)
            round_id = data.get("round_id", data.get("round"))
            if type(round_id) in (str, int):
                obs["round"] = str(round_id)
            cohort = data.get("cohort")
            verdict = data.get("validator")
            obs["check"] = verdict.get("passed") if isinstance(verdict, dict) else None
            if type(obs["check"]) is not bool:
                obs["check"] = None
            obs["cohort"] = cohort if isinstance(cohort, str) else None
            obs["origin"] = data.get("origin") or "native_cli"
            if obs["cohort"] and obs["check"] is True:
                for field in ("total_tokens", "elapsed_s", "provider_reported_usd", "billed_usd"):
                    obs[field + "_cohort"] = obs["cohort"]
            attribution = path.with_name("attribution.json")
            if attribution.exists():
                try:
                    info = read_record(root, attribution)
                    if (row["purpose"] != "experiment" or info["run_id"] != row["run_id"]
                            or not digest(info["candidate"], SHA1) or not digest(info["harness"], SHA1)
                            or not isinstance(info["round"], str) or not info["round"].strip()):
                        raise ValueError("invalid attribution")
                    obs.update(candidate=info["candidate"], harness=info["harness"], round=info["round"])
                    q = qualifications.get((obs["candidate"], info.get("qualifier_parent")))
                    if q and info.get("qualifier_parent") == q["parent"]:
                        obs.update(rtl=q["total"], rtl_cohort=(q["parent"], q["fixture"], tuple(q["cases"])))
                    matching = next((b for b in board if b["run"] == info.get("board_run")
                                     and b["candidate"] == obs["candidate"]), None)
                    if matching:
                        obs.update(board=matching["rate"], board_cohort=matching["contract"])
                    role_result = info.get("role_result")
                    if any(r["role"] == role_result and r.get("candidate") == obs["candidate"] for r in roles):
                        linked_roles.add(role_result)
                except error_types:
                    errors.append(str(attribution.relative_to(root)))
            observed.append(obs)
            events.append([time_label(path), f"{row['provider']} · {row['purpose']} · {row['status']}", None])
        except error_types:
            errors.append(str(path.relative_to(root)))
    stages = []
    tracked = [root / "progress.json", *root.glob("qualifications/*/progress.json")]
    for path in tracked:
        if not path.exists():
            continue
        try:
            data = read_record(root, path)
            if data.get("schema") != "qualification.v1" or not digest(data["candidate"], SHA1):
                raise ValueError("invalid qualification progress")
            for stage in data["stages"]:
                stages.append(dict(run=path.parent.name, candidate=data["candidate"], target=data["target"],
                                   name=stage["name"], tool=stage.get("tool"), status=stage["status"],
                                   time=stage.get("elapsed_seconds")))
            events.append([time_label(path), f"{data['target']} · {data['status']}", data["candidate"]])
        except error_types:
            errors.append(str(path.relative_to(root)))
    # Historical role outcomes carry provider identity but no model or metering.
    for role in roles:
        if role.get("time") and role["role"] not in linked_roles:
            observed.append(dict(provider=role["role"], model=None, purpose="experiment",
                                 time=role["time"], run_id="role-" + role["role"],
                                 round=None, harness=None, candidate=role["candidate"],
                                 rtl=role["cycles"], elapsed_s=role["elapsed"], board=None))
    matrix = model_matrix(observed)
    history = [{k: row.get(k) for k in ("provider", "model", "purpose", "time", "run_id",
                "round", "cohort", "origin", "harness", "candidate", "rtl", "rtl_change", "board", "board_change",
                "check", "elapsed_s", "elapsed_s_change", "total_tokens", "total_tokens_change",
                "provider_reported_usd", "provider_reported_usd_change", "billed_usd")}
               for row in sorted(observed, key=lambda r: r["time"], reverse=True)]
    meter.sort(key=lambda row: row.get("started_at") or "")
    board.sort(key=lambda x: x["time"])
    events.sort(reverse=True, key=lambda x: x[0])
    return dict(experiment=root.name, baseline=baseline, roles=roles, board=board,
                events=events, errors=errors, hardware=hardware, meter=meter, stages=stages, matrix=matrix, history=history)


class Handler(BaseHTTPRequestHandler):
    def __init__(self, *args, root, **kwargs):
        self.root = root
        super().__init__(*args, **kwargs)

    def do_GET(self):
        if self.path == "/":
            content = (HERE / "monitor.html").read_bytes()
            mime = "text/html; charset=utf-8"
        elif self.path == "/api/snapshot":
            content = json.dumps(snapshot(self.root), allow_nan=False).encode()
            mime = "application/json"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, fmt, *args):
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("experiment", type=Path)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    root = args.experiment.resolve()
    if not root.is_dir():
        parser.error("experiment must be an existing directory")
    server = ThreadingHTTPServer(("127.0.0.1", args.port), partial(Handler, root=root))
    print(f"http://127.0.0.1:{server.server_port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
