"""Compare KV attention schedules under one numerical and modeled resource contract."""
from collections import deque
import hashlib
import heapq
import json
import math
from pathlib import Path
from random import Random

from check import dense, tiled, verify


def split_attention(query, keys, values, page):
    """Compute independent page partials and combine them in reverse order."""
    width = len(query)
    partials = []
    for start in range(0, len(keys), page):
        page_keys, page_values = keys[start:start + page], values[start:start + page]
        logits = [math.fsum(a * b for a, b in zip(query, row)) / math.sqrt(width)
                  for row in page_keys]
        peak = max(logits)
        weights = [math.exp(logit - peak) for logit in logits]
        numerator = [math.fsum(w * row[j] for w, row in zip(weights, page_values))
                     for j in range(width)]
        partials.append((peak, math.fsum(weights), numerator))
    peak = max(partial[0] for partial in partials)
    scales = [math.exp(partial[0] - peak) for partial in partials]
    denominator = math.fsum(scale * partial[1] for scale, partial in zip(scales, partials))
    return [math.fsum(scale * partial[2][j] for scale, partial in zip(scales, partials)) / denominator
            for j in range(width)]


def schedule(pages, buffers, workers, link_bytes, compute_per_token):
    ready = deque()
    inflight, active = [], []
    admitted = completed = link_free_at = peak = 0
    for cycle in range(1000000):
        while active and active[0] <= cycle:
            heapq.heappop(active)
            completed += 1
        if completed == len(pages):
            return cycle, peak
        while inflight and inflight[0][0] <= cycle:
            _, index = heapq.heappop(inflight)
            ready.append(index)
        while ready and len(active) < workers:
            index = ready.popleft()
            tokens, _, _ = pages[index]
            heapq.heappush(active, cycle + tokens * compute_per_token)
        if admitted < len(pages) and admitted - completed < buffers:
            _, media_latency, size = pages[admitted]
            link_free_at = max(cycle + media_latency, link_free_at) + math.ceil(size / link_bytes)
            heapq.heappush(inflight, (link_free_at, admitted))
            admitted += 1
            peak = max(peak, admitted - completed)
    raise RuntimeError("schedule exceeded the model cycle limit")


def main():
    contract_path = Path(__file__).with_name("contract.json")
    parameters = json.loads(Path(__file__).with_name("exploration.json").read_text())
    contract = json.loads(contract_path.read_text())
    rng = Random(270)
    width = contract["head_dimension"]
    keys, values, queries = [
        [[rng.uniform(-1, 1) for _ in range(width)] for _ in range(count)]
        for count in (145, 145, contract["query_heads"])
    ]
    expected = [dense(query, keys, values, len(keys) - 1, None) for query in queries]
    evidence = []
    token_bytes = 2 * contract["kv_heads"] * width * parameters["bytes_per_kv_element"]
    for name, candidate in parameters["candidates"].items():
        buffers, workers = candidate["buffers"], candidate["workers"]
        for page in contract["page_sizes_tokens"]:
            item = {"candidate": name, "page_tokens": page,
                    "reserved_kv_buffer_bytes": buffers * page * token_bytes}
            if item["reserved_kv_buffer_bytes"] > parameters["kv_buffer_limit_bytes"]:
                evidence.append(dict(item, status="rejected_kv_buffer_budget"))
                continue
            errors = []
            for query, reference in zip(queries, expected, strict=True):
                observed = (split_attention(query, keys, values, page) if workers > 1
                            else tiled(query, keys, values, len(keys) - 1, None, page))
                errors.append(verify(reference, observed, contract["absolute_tolerance"]))
            measurements = {}
            for scenario, delays in parameters["media_delays_cycles"].items():
                context = parameters["context_tokens"]
                # Delay bands repeat at fixed token offsets for every page size.
                pages = [(min(page, context - start), delays[(start // 128) % len(delays)],
                          min(page, context - start) * token_bytes)
                         for start in range(0, context, page)]
                cycles, peak = schedule(
                    pages, buffers, workers, parameters["link_bytes_per_cycle"],
                    parameters["compute_cycles_per_token_per_worker"],
                )
                if workers > 1:
                    cycles += len(pages) * parameters["merge_cycles_per_page"]
                measurements[scenario] = {"cycles": cycles, "peak_pages_in_flight": peak}
            evidence.append(dict(item, status="passed_software_reference",
                                 max_absolute_error=max(errors), scenarios=measurements))
    print(json.dumps({"scope": "synthetic schedule estimate and FP64 software comparison",
                      "contract_sha256": hashlib.sha256(contract_path.read_bytes()).hexdigest(),
                      "parameters": parameters, "evaluations": evidence}, indent=2))


if __name__ == "__main__":
    main()
