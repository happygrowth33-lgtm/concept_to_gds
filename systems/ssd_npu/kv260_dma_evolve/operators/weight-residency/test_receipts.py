"""Mutate actual v2 provider-double receipts. Every corrupted trace must fail the independent gate."""
from copy import deepcopy
import json
from pathlib import Path
import sys
from check_receipts import read_records,validate


def run(path):
    with path.open() as f:base=read_records(f)
    validate(base,"resident",0,2)
    def change(tag,i,key,value):
        return lambda r:r[tag][i].update({key:value})
    cases={
        "same_shape_K_claims_V_identity":change("FC_BODY4",1,"tensor","blk.0.attn_v.weight"),
        "duplicate_slot":change("FC_BODY4",1,"slot","2"),
        "after_seal_weight_copy":change("FC_BODY4",33,"warm_weight_user_bytes","16"),
        "kernel_meter_detects_hidden_copy":change("FC_PRJ4_COPY_FINAL",0,"final_total",str(int(base["FC_PRJ4_COPY_FINAL"][0]["final_total"])+16)),
        "missed_cold_stage":change("FC_PRJ4_COPY_PREPARED",0,"prepared_total","321"),
        "bad_run_counter":change("FC_BODY4",2,"resident_runs","2"),
        "wrong_epoch":change("FC_BODY4",5,"epoch","702"),
        "bad_child_slice":change("FC_BODY4_CHILD",1,"start","32"),
        "one_child_missing":lambda r:r["FC_BODY4_CHILD"].pop(3),
        "one_command_missing":lambda r:r["FC_BODY4"].pop(3),
        "bad_meter_source":change("FC_PRJ4_COPY_FINAL",0,"source","api_geometry"),
        "missing_copy_total":lambda r:r["FC_PRJ4_COPY_FINAL"].clear(),
        "wrong_per_call_probe":change("FC_PRJ4_COPY_CMD",13,"command_weight_user_bytes","1"),
        "missing_per_call_probe":lambda r:r["FC_PRJ4_COPY_CMD"].pop(13),
        "purged_probe_stream":lambda r:r["FC_PRJ4_COPY_CMD"].clear(),
    }
    rejected=[]
    for name,mutator in cases.items():
        records=deepcopy(base);mutator(records)
        try:validate(records,"resident",0,2)
        except ValueError:rejected.append(name)
        else:raise RuntimeError(f"accepted invalid fixture {name}")
    print(json.dumps({"fixture":"native provider+PRJ4 userspace device double","negative_cases_rejected":rejected},indent=2))

if __name__=="__main__":run(Path(sys.argv[1]))
