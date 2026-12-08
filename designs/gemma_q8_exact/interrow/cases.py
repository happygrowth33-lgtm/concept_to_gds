"""Produce private bounded native streams and expected words for the row-overlap bench."""
import struct

def f32(x):return struct.unpack('<f',struct.pack('<f',x))[0]

def quantize(hidden):
    vals=struct.unpack('<640f',hidden[:2560]);out=bytearray()
    for i in range(0,640,32):
        g=vals[i:i+32];d=f32(max(map(abs,g))/127);inv=f32(1/d) if d else 0
        out.extend(struct.pack('<e32b',d,*(round(f32(x*inv)) for x in g)))
    return bytes(out)+bytes(8)

def row_scores(act,w):
    exact=[[0.0]*4 for _ in range(2)];upper=[[0.0]*4 for _ in range(2)];high=bytearray()
    for b in range(20):
        xs,*x=struct.unpack_from('<e32b',act,34*b);ws,*v=struct.unpack_from('<e32b',w,34*b)
        scale=xs*ws
        high.extend(w[34*b:34*b+2]);high.extend(((v[i]>>4)&15)|((v[i+1]>>4)<<4&240) for i in range(0,32,2))
        for l in range(4):
            indices=[j for j in range(32) if (j%8)//2==l]
            raw=sum(v[j]*x[j] for j in indices)
            bound=sum(max((x[j]*(v[j]//16*16+k) for k in (0,15)),key=lambda t:t*scale) for j in indices)
            for a,vv in ((exact,raw),(upper,bound)):
                a[b%2][l]=f32(a[b%2][l]+f32(vv*scale))
    def reduce(a):
        z=[f32(f32(l[0]+l[1])+f32(l[2]+l[3])) for l in a]
        return struct.pack('<f',f32(sum(z)))
    return bytes(high),reduce(exact),reduce(upper)

def generate(out,head,hidden,proj,fixtures):
    count=256
    out.mkdir()
    def write(name,act,w,gold):
        d=out/name;d.mkdir()
        for n,data in [('act',act),('w',w),('gold',gold)]: (d/n).write_bytes(data)
    act=quantize(hidden.read_bytes());n=count*680
    with head.open('rb') as f:raw=f.read(n)
    high=bytearray();scores=bytearray();bounds=bytearray()
    for i in range(count):
        h,s,u=row_scores(act,raw[i*680:(i+1)*680]);high+=h;scores+=s;bounds+=u
    write('lm',act,raw,scores);write('upper',act,high,bounds)
    for tag,key,offset,actfile,goldfile,k in [
        ('q','op16-blk.0.attn_q.weight',870400,'act.bin','gate.bin',20),
        ('attn_output','op16-blk.0.attn_output.weight',174080,'act.bin','gate.bin',32),
        ('gate','L10-decode-0',14970880,'act.bin','gate.bin',20),
        ('up','L10-decode-0',14970880+1392640,'act.bin','up.bin',20),
        ('down','L10-decode-0',13578240,'hidden.bin','down.bin',64)]:
        d=fixtures/key
        with proj.open('rb') as f:f.seek(offset);w=f.read(count*k*34)
        write(tag,(d/actfile).read_bytes(),w,(d/goldfile).read_bytes()[:4*count])
    # Q8 negative scale, cancellation, odd row parity, single-block and held output tests.
    # An independent float32 calculation in the raw-interface driver checks every score.
    return count
