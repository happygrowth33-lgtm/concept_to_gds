"""Check native-compatible C against archived flash outputs and original dense64 gold."""
import ctypes
import json
import subprocess
import tempfile

import numpy as np

from verify import HERE, TOL, cast16, dense64, load, metrics


def main():
    all_native, all_gold = [], []
    bit_match = 0
    first = None
    report={"tolerance_abs":TOL,"prompt_phase":{}}
    array = np.ctypeslib.ndpointer(dtype=np.float32,flags="C_CONTIGUOUS")
    with tempfile.TemporaryDirectory() as temp:
        dll = temp+"/native_compat.so"
        subprocess.run(["cc","-O2","-std=c11","-ffp-contract=off","-shared","-fPIC",
                        str(HERE/"native_compat.c"),"-lm","-o",dll],check=True)
        fn = ctypes.CDLL(dll).native_compat
        fn.argtypes = [array,array,array,ctypes.c_int,array]
        fn.restype = None
        for name in ("short","storage"):
            for graph,t in sorted(load(HERE/(name+".bin")).items()):
                q=t["Qcur-0"][1]
                k=t["cache_k"][1][0]
                v=t["cache_v"][1][0]
                native=t["native_output"][1]
                pos=t["positions"][1].ravel().astype(int)
                raw_mask=t["mask"][1][0]
                phase_native,phase_gold=[],[]
                for j,position in enumerate(pos):
                    allowed=np.isfinite(raw_mask[j])
                    assert np.array_equal(np.flatnonzero(allowed),np.arange(position+1))
                    assert np.array_equal(raw_mask[j,allowed],np.zeros(position+1))
                    kk=np.ascontiguousarray(k[allowed])
                    vv=np.ascontiguousarray(v[allowed])
                    assert np.array_equal(kk,cast16(kk)) and np.array_equal(vv,cast16(vv))
                    got=np.zeros((4,256),dtype=np.float32)
                    for h in range(4):
                        fn(q[j,h],kk,vv,len(kk),got[h])
                    equal=got.view(np.uint32)==native[j].view(np.uint32)
                    bit_match+=int(equal.sum())
                    if not equal.all() and first is None:
                        h,d=map(int,np.argwhere(~equal)[0])
                        first={"prompt":name,"graph":graph,"position":int(position),"head":h,"dimension":d,
                               "expected":float(native[j,h,d]),"actual":float(got[h,d])}
                    reference=dense64(q[j].astype(np.float64)@kk.astype(np.float64).T/16.,vv)
                    phase_native.append(got.astype(np.float64)-native[j])
                    phase_gold.append(got.astype(np.float64)-reference)
                all_native+=phase_native
                all_gold+=phase_gold
                report["prompt_phase"][name+"_"+("prefill" if graph==0 else "decode")]={
                    "v2_vs_native_cpu":metrics(phase_native),"v2_vs_dense64_fp32_query":metrics(phase_gold)}
    report.update({"v2_vs_native_cpu":metrics(all_native),"v2_vs_dense64_fp32_query":metrics(all_gold),
                   "native_float32_bit_matches":bit_match,"first_bit_mismatch":first})
    (HERE/"native-results.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps({k:v for k,v in report.items() if k!="prompt_phase"},indent=2))
if __name__=="__main__":
    main()
