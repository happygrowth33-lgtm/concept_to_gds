"""Exercise the loaded KHC1 row with independently computed signed partials."""
import ctypes
import json
import os
from pathlib import Path
import random
import sys
os.environ["KHC_PHASE"]="warmup"
call=ctypes.CDLL(str(Path(sys.argv[1]).resolve()),use_errno=True).khc_dot_raw
call.argtypes=[ctypes.c_void_p,ctypes.c_void_p,ctypes.POINTER(ctypes.c_int32)]
call.restype=ctypes.c_int
rng=random.Random(260)
for case in range(6):
    inputs=[]
    for side in range(2):
        if case==0: xs=[-128]*640
        elif case==1: xs=[127 if ((i+side)%2) else -128 for i in range(640)]
        elif case==2: xs=[(i+side)%256-128 for i in range(640)]
        else: xs=[rng.randrange(-128,128) for _ in range(640)]
        inputs.append(xs)
    packets=[b"".join(b"\x00\x3c"+bytes(v&255 for v in xs[i:i+32]) for i in range(0,640,32)) for xs in inputs]
    expected=[sum(inputs[0][b*32+i]*inputs[1][b*32+i] for i in range(32) if (i%8)//2==k)
              for b in range(20) for k in range(4)]
    result=(ctypes.c_int32*80)()
    if call(*packets,result)!=0 or list(result)!=expected: raise RuntimeError(f"physical row {case} failed")
print(json.dumps({"physical_cases":6,"signed_partials_verified":480}))
