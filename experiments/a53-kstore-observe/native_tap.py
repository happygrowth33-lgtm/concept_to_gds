# Run under GDB Python at the original executable's main. All tensor reads are from
# post-evaluation callbacks. No calls into the process and no tensor writes.
import gdb
import os
import json
from pathlib import Path

inf=gdb.selected_inferior()
def raw(addr,n):return bytes(inf.read_memory(addr,n))
def u(addr,n=8):return int.from_bytes(raw(addr,n),'little')
layout=list(map(int,Path('layout.txt').read_text().split()))
size,ne,nb,op,src,data,name=layout
def tensor(t):
    return (raw(t+name,64).split(b'\0')[0].decode(),[u(t+ne+8*i) for i in range(4)],
            [u(t+nb+8*i) for i in range(4)],u(t+data))
def save(key,buf):Path(key).write_bytes(buf)
maps=Path('/proc/%d/maps'%inf.pid).read_text()
Path('mapped-files.txt').write_text('\n'.join(sorted(set(line.split()[-1] for line in maps.splitlines() if '/' in line)))+'\n')
exe=os.path.realpath('/proc/%d/exe'%inf.pid)
base=next(int(row.split('-')[0],16) for row in maps.splitlines() if row.endswith(exe) and row.split()[2]=='00000000')
# The original executable lacks debug types. Obtain relative symbol addresses from its actual nm output.
symbols={row.split()[-1]:int(row.split()[0],16) for row in Path('nm.txt').read_text().splitlines()}
cb=base+symbols['_ZL7observeP11ggml_tensorbPv']; seq=base+symbols['_ZL3seq']; graph=base+symbols['_ZL11graph_index']
expected={576:'Kcur-14',577:'Vcur-14',580:'cache_k_l14 (view)',582:'cache_v_l14 (view)'}
records={}
class Tap(gdb.Breakpoint):
    def stop(self):
        t=int(gdb.parse_and_eval('$x0')); step=u(seq,4)
        found,shape,stride,ptr=tensor(t)
        if u(graph,4)!=0 or found!=expected[step]:raise ValueError('unexpected node '+str((step,found)))
        records[step]={'name':found,'shape':shape,'strides':stride}
        if step in (576,577):
            assert shape in ([256,1,6,1],[256,6,1,1]) and stride[0]==4
            save('s%d.f32'%step,raw(ptr,6144))
        else:
            a=tensor(u(t+src));idx=tensor(u(t+src+8))
            assert shape==[256,256,1,1] and stride[:2]==[2,512] and a[1]==[256,6,1,1] and a[2][:2]==[4,1024]
            r=[u(idx[3]+i*idx[2][0]) for i in range(6)]
            if r!=list(range(6)):raise ValueError('bad row indices')
            save('s%d.rows.i64'%step,b''.join(i.to_bytes(8,'little') for i in r))
            save('s%d.input.f32'%step,b''.join(raw(a[3]+i*a[2][1],1024) for i in range(6)))
            save('s%d.stored.f16'%step,b''.join(raw(ptr+i*stride[1],512) for i in r))
        return step==582
bp=Tap('*0x%x'%cb,type=gdb.BP_HARDWARE_BREAKPOINT)
bp.condition='$x1 == 0 && *(unsigned int*)0x%x == 0 && ('%graph + ' || '.join('*(unsigned int*)0x%x == %d'%(seq,s) for s in expected)+')'
gdb.execute('continue')
if set(records)!=set(expected):raise RuntimeError('missing callback records: '+str(records))
bp.delete()
Path('callback.json').write_text(json.dumps(records,sort_keys=True,indent=2)+'\n')
gdb.execute('continue')
if int(gdb.parse_and_eval('$_exitcode'))!=0:raise RuntimeError('inferior exit')
