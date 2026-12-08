"""Extract exactly the layer 14 Q8 output-matrix input and F32 V output from the original packed stream."""
import struct
from pathlib import Path
def cuts(path):
    out={};pos=0;count=0
    with path.open('rb') as f:
        while h:=f.read(20):
            graph,step,k,n,b=struct.unpack('<5I',h)
            if not k or k%32 or not n or b not in [1,6]:raise ValueError('projection record shape')
            a=f.read(k//32*34*b);y=f.read(n*b*4)
            if len(y)!=n*b*4:raise ValueError('truncated record')
            if graph==0 and step==591:
                if (k,n,b)!=(1024,640,6):raise ValueError('s591 geometry')
                out['s591.q8']=a
            if graph==0 and step==577:
                if (k,n,b)!=(640,256,6):raise ValueError('s577 geometry')
                out['s577.proj.f32']=y
            count+=1
    if count!=254 or len(out)!=2:raise ValueError('incomplete capture')
    return out
if __name__=='__main__':
    for key,value in cuts(Path('short.proj.bin')).items():Path(key).write_bytes(value)
