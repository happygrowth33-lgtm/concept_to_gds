"""Compare generated target tables to the initialized target library and earlier target RoPE export."""
import argparse
import hashlib
import json
from pathlib import Path
import struct

arg = argparse.ArgumentParser()
arg.add_argument("actual", type=Path)
arg.add_argument("host", type=Path)
arg.add_argument("runtime_gelu", type=Path)
arg.add_argument("prior_rope", type=Path)
args=arg.parse_args()

def checked(path, size):
    data=path.read_bytes()
    if len(data)!=size: raise ValueError(f"{path} has {len(data)} bytes, expected {size}")
    return data

def sha(data):
    return hashlib.sha256(data).hexdigest()

def mismatch(left, right, width):
    if len(left)!=len(right) or len(left)%width: raise ValueError("unaligned comparison")
    return [i//width for i in range(0,len(left),width) if left[i:i+width]!=right[i:i+width]]

lengths={"gelu.bin":131072,"rope-local.bin":2097152,"rope-global.bin":2097152}
target={k:checked(args.actual/k,n) for k,n in lengths.items()}
host={k:checked(args.host/k,n) for k,n in lengths.items()}
runtime=checked(args.runtime_gelu,131072)
prior=checked(args.prior_rope,2*256*256*4)
dif=mismatch(runtime,target["gelu.bin"],2)
def isnan(i):return (i&0x7fff)>0x7c00
hostdiff=mismatch(target["gelu.bin"],host["gelu.bin"],2)
def gelu_report(indices):
    return {"all":len(indices),"nan_inputs":sum(isnan(i) for i in indices),
            "non_nan_inputs":sum(not isnan(i) for i in indices),
            "reachable_inputs":sum((i & 0x7fff)<=0x4900 for i in indices)}

report={"target_sha256":{k:sha(v) for k,v in target.items()},"exact_bytes":lengths,
        "target_library_gelu_sha256":sha(runtime),"target_generator_vs_initialized_library":gelu_report(dif),
        "target_vs_mac_gelu_generator":gelu_report(hostdiff),"loader_gelu_sha256":sha(runtime),
        "order":"RoPE little-endian fp32 [position][128 pairs][cos,sin], previous 256p local half then global half"}
for j,name in enumerate(["rope-local.bin","rope-global.bin"]):
    subset=prior[j*256*256*4:(j+1)*256*256*4]
    report[name]={"first256_target_diff_words":len(mismatch(target[name][:len(subset)],subset,4)),
                  "target_vs_mac_2048_diff_words":len(mismatch(target[name],host[name],4)),
                  "loader_sha256":sha(target[name]),"target_vs_mac_2048_total_words":2048*256}
print(json.dumps(report,indent=2))
