#!/usr/bin/env python3
"""Use local Gemma to propose a bounded experiment for a frozen storage program."""
import argparse
from http.client import HTTPConnection
import json
import re
import subprocess
import sys

from campaign import ROOT, digest, write_json


CHOICES = ("baseline_only", "compare_pipeline")
SCHEMA = {
    "type": "object",
    "properties": {"experiment": {"type": "string", "enum": list(CHOICES)}},
    "required": ["experiment"],
    "additionalProperties": False,
}
PROMPT = """Select one experiment for a storage-side INT8 vector filter.
The existing one-stage baseline is always evaluated. Its area is smaller.
The two-stage pipeline adds a register and may reduce switching power while
accepting one record per cycle. Its latency might be higher.
The purpose of this experiment is to measure that tradeoff before release.
Choose compare_pipeline to test both implementations, or baseline_only for
a baseline smoke test. Output your choice as JSON under the key experiment."""
OPTIONS = {"temperature": 0, "seed": 29, "num_predict": 48, "num_ctx": 1024}


def request(method, path, payload=None):
    connection = HTTPConnection("127.0.0.1", 11434, timeout=90)
    try:
        connection.request(method, path, None if payload is None else json.dumps(payload),
                           {"Content-Type": "application/json"})
        response = connection.getresponse()
        data = response.read()
        if response.status != 200:
            raise ValueError(f"Ollama {path} returned {response.status}: {data.decode(errors='replace')[:200]}")
        return json.loads(data)
    finally:
        connection.close()


def model_digest(name):
    for model in request("GET", "/api/tags")["models"]:
        if model["name"] == name:
            return model["digest"]
    raise ValueError(f"local model missing: run ollama pull {name}")


def decode(payload):
    def unique_object(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("Gemma response contains a duplicate key")
        return result

    proposal = json.loads(payload, object_pairs_hook=unique_object)
    if not isinstance(proposal, dict) or set(proposal) != {"experiment"}:
        raise ValueError("Gemma response must contain only the experiment key")
    if proposal["experiment"] not in CHOICES:
        raise ValueError("Gemma selected an unsupported experiment")
    return proposal


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", help="existing frozen and open storage program")
    parser.add_argument("--model", choices=("gemma3:270m", "gemma3:1b"), default="gemma3:270m")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", args.name):
        parser.error("invalid program name")
    program = ROOT / "build" / "storage-programs" / args.name
    freeze = program / "freeze.json"
    if not freeze.is_file() or (program / "release").exists():
        parser.error("Gemma requires an existing frozen program that is open")
    try:
        identity = model_digest(args.model)
        response = request("POST", "/api/generate", {
            "model": args.model, "prompt": PROMPT, "format": SCHEMA, "stream": False,
            "options": OPTIONS, "keep_alive": 0,
        })
        if not response.get("done") or model_digest(args.model) != identity:
            raise ValueError("generation did not complete with the selected local model")
        proposal = decode(response["response"])
        evidence = {
            "model": args.model, "model_digest": identity, "options": OPTIONS,
            "freeze_sha256": digest(freeze), "prompt": PROMPT, "proposal": proposal,
        }
        path = program / "gemma-proposal.json"
        write_json(path, evidence)
        print(f"Gemma selected {proposal['experiment']}. Proposal: {path}", flush=True)

        command = [sys.executable, str(ROOT / "scripts/storage-program.py"), "run", args.name]
        if proposal["experiment"] == "compare_pipeline":
            command.append("--sweep")
        subprocess.run(command, cwd=ROOT, check=True)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"storage Gemma: {error}\n")


if __name__ == "__main__":
    main()
