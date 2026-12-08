"""Read the released Gemma GGUF vocabulary and audit the post-MMIO host decode."""
import hashlib,json,struct
from pathlib import Path

def check(ok,msg):
    if not ok:raise ValueError(msg)
def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def vocabulary(model,ids):
    # GGUF v3 metadata types. Token bytes are decoded using the actual stored vocabulary.
    size={0:1,1:1,2:2,3:2,4:4,5:4,6:4,7:1,10:8,11:8,12:8}
    pieces={}
    with model.open('rb') as f:
        def number(fmt):
            return struct.unpack(fmt,f.read(struct.calcsize(fmt)))[0]
        def string():return f.read(number('<Q'))
        def skip(kind):
            if kind in size:f.seek(size[kind],1)
            elif kind==8:f.seek(number('<Q'),1)
            elif kind==9:
                sub=number('<I');count=number('<Q')
                if sub in size:f.seek(size[sub]*count,1)
                else:
                    for _ in range(count):skip(sub)
            else:raise ValueError('unknown GGUF type '+str(kind))
        check(f.read(4)==b'GGUF' and number('<I')==3,'GGUF header')
        number('<Q');fields=number('<Q')
        for _ in range(fields):
            name=string();kind=number('<I')
            if name==b'tokenizer.ggml.tokens':
                check(kind==9 and number('<I')==8,'vocabulary array type');count=number('<Q')
                for i in range(count):
                    if i in ids:pieces[i]=string()
                    else:skip(8)
                    if len(pieces)==len(set(ids)):break
                break
            skip(kind)
    check(set(pieces)==set(ids),'token ID outside vocabulary')
    def sentencepiece(token):
        if token.startswith(b'<0x') and token.endswith(b'>'):return bytes([int(token[3:-1],16)])
        return token.replace('▁'.encode(),b' ')
    return b''.join(sentencepiece(pieces[i]) for i in ids),{i:pieces[i].hex() for i in pieces}
def verify(d,logs,records):
    fixture=d/'ffn4-exact-run/sys-fixture'
    request=json.loads((fixture/'request.json').read_text())
    root=Path(__file__).resolve().parents[3]
    ollama_file=root/'systems/ssd_npu/gemma_board/evidence/ollama.json'
    native_file=d.parent/'kv260-gemma-live-ffn/board/three213/model/1-cpu-short.json'
    model=d.parent/'kv260-gemma-board/build/local/model.gguf'
    check(sha(ollama_file)==request['ollama_source_sha256'] and sha(native_file)==request['native_source_sha256'],'native/Ollama source identity')
    check(sha(model)==json.loads((fixture/'fixture.json').read_text())['model_sha256'],'GGUF')
    native=json.loads(native_file.read_text());ollama=json.loads(ollama_file.read_text())['prompts']['short']['response']
    prompt=request['prompt_ids'];check(prompt==native['prompt_ids'] and prompt[1:]==ollama['context'][:len(prompt)-1],'prompt/implicit BOS')
    mmio=[(int(i),int(v)) for line in logs.splitlines() if line.startswith('token,') for _,i,v in [line.split(',')]]
    ddr=[(int(p),int(v)) for line in logs.splitlines() if line.startswith('ddr_token,') for _,p,v in [line.split(',')]]
    ids=[v for _,v in mmio];n=len(request['expected_ids'])
    check(len(ids)==n and [i for i,v in mmio]==list(range(n)),'MMIO order')
    check(ddr==[(len(prompt)-1+i,v) for i,v in mmio],'DDR reported gather vs MMIO')
    for pos,value in ddr:
        op,data=records[pos,request['gather_last']]
        check(op==14 and len(data)==4 and struct.unpack('<I',data)[0]==value,'physical DDR bytes vs MMIO')
    check(ids==request['expected_ids']==native['output_ids'][:n]==ollama['context'][len(prompt)-1:len(prompt)-1+n],'oracle IDs')
    decoded,pieces=vocabulary(model,ids)
    check(decoded.hex()==request['expected_prefix_hex'] and native['delivered_hex'].startswith(decoded.hex()) and
          ollama['response'].encode().startswith(decoded),'decoded byte prefix')
    return {'prompt_ids':prompt,'observed_mmio_ids':ids,'observed_ddr_ids':[v for _,v in ddr],
            'host_decoded_hex':decoded.hex(),'host_source':'pinned GGUF tokenizer.ggml.tokens, Gemma SentencePiece space/byte expansion',
            'gguf_vocabulary_entries_hex':pieces,'gguf_sha256':sha(model),'native_sha256':sha(native_file),'ollama_sha256':sha(ollama_file)}
