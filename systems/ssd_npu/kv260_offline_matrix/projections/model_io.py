"""Read Q8_0 model tensor ranges and the pinned llama.cpp callback record format."""
import struct

import numpy as np


def tensor_directory(path):
    sizes = {0:1,1:1,2:2,3:2,4:4,5:4,6:4,7:1,10:8,11:8,12:8}
    with path.open("rb") as f:
        def field(fmt):
            return struct.unpack(fmt, f.read(struct.calcsize(fmt)))[0]

        def string():
            return f.read(field("<Q")).decode()

        def skip(kind):
            if kind == 8:
                f.seek(field("<Q"), 1)
            elif kind == 9:
                element, count = struct.unpack("<IQ",f.read(12))
                if element in sizes:
                    f.seek(sizes[element]*count,1)
                else:
                    for _ in range(count):
                        skip(element)
            else:
                f.seek(sizes[kind],1)

        magic, version, nt, nk = struct.unpack("<4sIQQ",f.read(24))
        assert magic==b"GGUF" and version==3
        alignment=32
        for _ in range(nk):
            name, kind=string(), field("<I")
            if name=="general.alignment":
                assert kind==4
                alignment=field("<I")
            else:
                skip(kind)
        tensors={}
        for _ in range(nt):
            name=string()
            shape=[field("<Q") for _ in range(field("<I"))]
            tensors[name]={"dims":shape,"type":field("<I"),"offset":field("<Q")}
        start=(f.tell()+alignment-1)//alignment*alignment
        for t in tensors.values():
            t["start"]=start+t["offset"]
        return tensors


def records(path):
    with path.open("rb") as f:
        while True:
            name=f.read(64)
            if not name:
                return
            graph,width,nin,rows,nout=struct.unpack("<5i",f.read(20))
            x=np.frombuffer(f.read(4*width*nin),dtype="<f4").reshape(nin,width)
            y=np.frombuffer(f.read(4*rows*nout),dtype="<f4").reshape(nout,rows)
            yield name.rstrip(b"\0").decode(),graph,x,y
