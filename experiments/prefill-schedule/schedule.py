"""Reference dependency, physical ring-slot and publication model; no arithmetic latency model."""
import hashlib
from collections import Counter, defaultdict

GLOBAL={5,11,17}
EPOCH=9 # Single 0x0c epoch write before begin in the frozen ffn_system.cpp harness.
SCRATCH=0x16000
ROW=1024
class Violation(ValueError): pass
def require(ok,why):
    if not ok: raise Violation(why)
def digest(x): return hashlib.sha256(x).hexdigest()
def tag(*args): return digest(repr(args).encode())
def first(layer,pos): return 0 if layer in GLOBAL else max(0,pos-511)
def slot(layer,pos): return (layer//6*35328+(layer%6)*512)+(pos if layer in GLOBAL else pos%512)
def keys(layer,pos): return range(first(layer,pos),pos+1)

def groups(deck,positions,gather,paired,early=False):
    ops=deck['ops']
    last=lambda p:deck['last_command'] if p in gather else deck['warmup_last_command']
    if not paired or len(positions)==1:
        return [('single',[(p,pc)]) for p in positions for pc in range(1,last(p)+1)]
    a,b=positions
    require(b==a+1 and a not in gather,'two known consecutive prompt positions required')
    plan=[]; pc=1
    while pc<=last(b):
        active=[p for p in positions if pc<=last(p)]
        op=ops[pc]['words'][0]
        if op==10:
            require(ops[pc+1]['words'][0]==11,'append/attention split')
            order=[(a,pc),(a,pc+1),(b,pc),(b,pc+1)]
            if early:order=[(a,pc),(b,pc),(a,pc+1),(b,pc+1)]
            plan.extend(('single',[item]) for item in order); pc+=2;continue
        if op in (16,17) and len(active)==2: plan.append(('shared-weight',[(p,pc) for p in active]))
        else: plan.extend(('single',[(p,pc)]) for p in active)
        pc+=1
    return plan

def accept_retire(issued,reply,quiescent,fault=False):
    # The native decoder drains stale/non-quiescent replies without advancing PC.
    if issued[:3]!=reply[:3] or not quiescent:return False
    require(not fault and issued[3:]==reply[3:],'endpoint byte ledger/fault')
    return True

def scratch_reads(w):
    op,_,k,n,a,b,_,_,_,_=w
    if op in (3,4,5,8,9,11): return [(a,k*4*(n if op==11 else 1))]
    if op in (10,12): return [(a,k*4),(b,k*4)]
    if op in (14,16,17): return [(a,((k//32*34+15)//16)*16)]
    if op in (1,2):return []
    raise Violation('unhandled opcode')

class Session:
    def __init__(self,epoch,start):
        require(epoch!=0,'zero epoch');self.epoch=epoch; self.next=start
        self.rows={}; self.public=[];self.commits=[];self.valid=True
        for l in range(18):
            for p in range(first(l,start-1),start): self.rows[slot(l,p)]=(p,tag('prior',l,p))
    def publish(self,p,epoch,pending,success=True):
        require(self.valid and p==self.next and epoch==self.epoch,'public session order/epoch')
        if not success:
            self.valid=False;self.public.append((p,'endpoint_fault'));return
        require(len(pending)==18,'incomplete KV commit')
        for l,(rowpos,val) in pending.items():
            require(rowpos==p,'wrong KV owner')
            self.rows[slot(l,p)]=(p,val)
        self.commits.append((p,tuple(sorted(pending.items()))))
        self.public.append((p,'ok'));self.next+=1

def simulate(deck,positions,tokens,gather,paired=False,epoch=EPOCH,alias=False,early=False,future=False,wrong_epoch=False,
             session=None,fail=None,inventory=False,abort_pc=24):
    s=session or Session(epoch,positions[0]);require(s.next==positions[0] and s.valid,'contiguous admission')
    require(len(positions) in (1,2) and positions==list(range(s.next,s.next+len(positions))), 'nonconsecutive admission')
    require(all(0<=p<deck['rope_positions'] and p in tokens and 0<=tokens[p]<262144 for p in positions),'position/token argument')
    plan=groups(deck,positions,gather,paired,early); scratch={};written={}; returned={}
    nextpc={p:1 for p in positions}; counts=Counter();dependencies=defaultdict(set); lifetime={}; retire_tags=[]
    pending={p:{} for p in positions}; shadow={}; out_hashes={};attn_reads=0
    for t,(kind,bundle) in enumerate(plan):
        counts[kind]+=1
        for p,pc in bundle:
            if fail is not None and ((p==fail and pc>=abort_pc) or (fail==positions[0] and p!=fail and pc>=abort_pc)):continue
            ctx=(p-positions[0]) if paired and not alias else 0
            ec=epoch+int(wrong_epoch and p!=positions[0])
            require(ec==s.epoch and nextpc[p]==pc,'retire position/index/epoch'); nextpc[p]+=1
            e=deck['ops'][pc];w=e['words'];op,labels,k,n,a,b,c,d,rd,wr=w;l=e['layer']
            ret=(ec,p,pc,op,rd+(1024*len(keys(l,p)) if op==11 else 0),wr)
            require(accept_retire(ret,ret,True),'missing DMA retire')
            ident=(p,pc);parents=[]; version_ids=[]
            for address,size in scratch_reads(w):
                require(address>>28==4 and (address&0xfffffff)+size<=SCRATCH,'scratch read bounds')
                start=address&0xfffffff
                for q in range(start,start+size,16):
                    owner=scratch.get((ctx,q));require(owner is not None and owner[0]==p,'missing/aliased scratch producer')
                    if not parents or parents[-1]!=owner:parents.append(owner)
                if inventory:
                    for owner in set(parents):lifetime[owner]['last_read_group']=t
            dependencies[ident].update(parents)
            version_ids=[written[parent] for parent in parents]
            if op==2: version_ids.append(tag('prompt_input',tokens[p]))
            if op==8: version_ids.append(tag('rope',p,l in GLOBAL))
            if op==10:
                predecessor=p-1
                if predecessor>=positions[0]:
                    require(l in pending[predecessor],'KV append before predecessor')
                    dependencies[ident].add((predecessor,pc))
                val=tag('packed_KV',*version_ids); pending[p][l]=(p,val)
                shadow[slot(l,p)]=(p,val)
            if op==11:
                order=list(keys(l,p))
                if future: order.append(p+1)
                read=[]
                for q in order:
                    location=slot(l,q); row=shadow.get(location,s.rows.get(location))
                    require(q<=p,'future K/V visible')
                    require(row is not None and row[0]==q,'KV overwritten before last read')
                    read.append(row[1])
                version_ids.append(tag('chronological K/V',*read));attn_reads+=len(read)
                dependencies[ident].update((q,pc-1) for q in order if q in positions)
            if op==10 and p!=positions[0] and paired and not early:
                # Quiescent preceding query before the adjacent position can overwrite a live slot.
                dependencies[ident].add((p-1,pc+1))
            v=tag(ec,p,pc,tuple(w),*version_ids); written[ident]=v
            if d>>28==4:
                off=d&0xfffffff
                require(off+wr<=SCRATCH,'scratch write exceeds context')
                for q in range(off,off+wr,16):scratch[ctx,q]=ident
                if inventory:lifetime[ident]=dict(position=p,pc=pc,name=e['name'],context=ctx,
                    byte_offset=off,bytes=wr,birth_group=t,last_read_group=t)
            retire_tags.append(ret)
            if pc==(deck['last_command'] if p in gather else deck['warmup_last_command']):
                returned[p]=v
    for p in positions:
        if p==fail:
            s.publish(p,epoch,{},False);break
        s.publish(p,epoch,pending[p])
        out_hashes[p]=returned[p]
    return {'values':written,'output':out_hashes,'session':s,'counts':counts,'lives':lifetime,'dependencies':dependencies,
            'retire':retire_tags,'kv_rows_read':attn_reads,'plan':plan}
