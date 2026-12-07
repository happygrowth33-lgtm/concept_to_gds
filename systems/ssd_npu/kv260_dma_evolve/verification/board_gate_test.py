#!/usr/bin/env python3
"""Exercise the Gen1 transport receipt gate using full-model software-shim logs."""

import argparse
import copy
import itertools
import json
from pathlib import Path

from board_gate import ARMS, check_return, parse_events, schedule


def main():
    p = argparse.ArgumentParser()
    p.add_argument("mock_host_qa", type=Path)
    args = p.parse_args()
    output = []
    for prompt in ("short","storage"):
        for arm in ("dma","mmio"):
            path = args.mock_host_qa/f"{prompt}-{arm}.log"
            raw = parse_events(path,("PFL_RETURN","PFL_LAUNCH"))
            launches = raw["PFL_LAUNCH"]
            assert launches and all(x["backend"] == "mock" for x in launches)
            check_return(raw,launches,arm)
            output.append({"case":f"{prompt}-{arm}","tiles":len(launches)})
    dma = parse_events(args.mock_host_qa/"storage-dma.log",("PFL_RETURN","PFL_LAUNCH"))
    cases = (("overcounted_bytes","write_bytes",262145,"DDR writeback count"),
             ("missing_b_responses","b_responses",0,"DDR writeback count"),
             ("extra_pio_reads","pio_words",2,"False result PIO count"),
             ("wrong_tail_start","first",16,"mode/tile mismatch"),
             ("bus_error","write_fault",1,"has a write fault"))
    rejected = []
    for why,key,bad,match in cases:
        candidate = copy.deepcopy(dma)
        candidate["PFL_RETURN"][-1][key] = bad
        try:
            check_return(candidate,candidate["PFL_LAUNCH"],"dma")
        except ValueError as exc:
            assert match in str(exc)
            rejected.append({"case":why,"error":str(exc)})
        else:
            raise AssertionError(f"Transport mutation survived: {why}")
    plan = schedule(False)
    for pr in ("short","storage"):
        orders = {tuple(a for r,p,a,q in plan if r==round_id and p==pr and not q)
                  for round_id in range(1,7)}
        assert orders == set(itertools.permutations(ARMS))
    print(json.dumps({"scope":"Deterministic gate test with Gemma software-shim telemetry",
                      "matched":output,"rejected":rejected,
                      "all_arm_orders_per_search_prompt":True},indent=2))


if __name__=="__main__":
    main()
