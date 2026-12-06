#!/usr/bin/env python3
"""Validate greedy delivery independently with a local Ollama instance using the same GGUF."""
import argparse
import json
from pathlib import Path
import urllib.request

p = argparse.ArgumentParser()
p.add_argument("url")
p.add_argument("model")
p.add_argument("reference", type=Path)
args = p.parse_args()
source = Path(__file__).resolve().parent
reference = json.loads(args.reference.read_text())

def call(path, body=None):
    request = urllib.request.Request(args.url + path, None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.load(response)

record = {"ollama_version": call("/api/version")["version"], "prompts": {}}
for name, prompt in json.loads((source / "prompts.json").read_text()).items():
    request = {"model": args.model, "prompt": prompt, "template": "{{.Prompt}}", "stream": False,
               "options": {"temperature": 0, "top_k": 1, "repeat_penalty": 1,
                           "num_predict": 16, "num_ctx": 256}}
    response = call("/api/generate", request)
    ref = reference[name]
    matches = (response["response"].encode().hex() == ref["delivered_hex"]
               and response["context"] == ref["prompt_ids"][1:] + ref["output_ids"]
               and response["eval_count"] == len(ref["output_ids"])
               and response["done_reason"] == "length")
    record["prompts"][name] = {"request": request, "response": response, "agrees": matches}
print(json.dumps(record, indent=2))
if not all(row["agrees"] for row in record["prompts"].values()):
    raise SystemExit(1)
