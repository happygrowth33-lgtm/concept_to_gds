"""Independent causal/local span checks. Forbidden rows contain invalid halves."""
from pathlib import Path
import struct,sys
d=Path(sys.argv[1]);d.mkdir(exist_ok=True,parents=True)
def case(tag,pos,lo,hi,local):
    n=hi-lo+1;m=max(0,pos-511) if local else 0
    kv=bytearray();expected=0.
    for k in range(lo,hi+1):
        val=(-1. if k%2 else 1.)*(.5 if k%3 else .25)
        if m<=k<=pos:
            expected+=val
            raw=struct.pack('<ee',0.,val)
        else:raw=struct.pack('<HH',0x7e00,0x7e00)
        kv+=raw*256
    (d/(tag+'.bin')).write_bytes(struct.pack('<4I',pos,lo,n,local)+bytes(4096)+kv)
    inv=struct.unpack('<f',struct.pack('<f',1/(pos+1-m)))[0]
    (d/(tag+'.gold')).write_bytes(struct.pack('<f',expected*inv)*1024)
    return tag
tags=[case('local512-ring',512,0,514,1),case('local786-trimmed',786,275,789,1),case('global786',786,0,789,0)]
(d/'list.txt').write_text('\n'.join(tags)+'\n')
