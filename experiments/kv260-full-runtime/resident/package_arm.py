"""Build a deterministic userspace package from pinned local Linux ELF outputs."""
import argparse
import gzip
import hashlib
import io
import json
import tarfile
from pathlib import Path
from runtime import CONTRACT, digest, read_deck

p=argparse.ArgumentParser()
for n in ('library','companions','deck','out','receipt'):
    p.add_argument('--'+n,type=Path,required=True)
a=p.parse_args()
here=Path(__file__).resolve().parent
read_deck(a.deck)
inputs={n:(here/n).read_bytes() for n in ('runtime.py','arena-contract.json','README.md')}
inputs['libresident.so']=a.library.read_bytes()
inputs['deck.json']=a.deck.read_bytes()
with tarfile.open(a.companions) as comp:
    for n in ('libggml-base.so','libggml.so','libggml-cpu.so','libllama.so'):
        inputs[n]=comp.extractfile(n).read()
for name,data in inputs.items():
    if name.endswith('.so') and (data[:6]!=b'\x7fELF\x02\x01' or int.from_bytes(data[18:20],'little')!=183):
        raise ValueError(f'{name} is not an AArch64 ELF')
files={n:hashlib.sha256(dat).hexdigest() for n,dat in sorted(inputs.items())}
inputs['SHA256SUMS']=''.join(f'{h}  {n}\n' for n,h in files.items()).encode()
with a.out.open('wb') as raw,gzip.GzipFile(fileobj=raw,filename='',mode='wb',mtime=0) as gz,tarfile.open(mode='w|',fileobj=gz) as tf:
    for name,data in sorted(inputs.items()):
        info=tarfile.TarInfo(name);info.size=len(data);info.mode=0o644
        tf.addfile(info,io.BytesIO(data))
a.receipt.write_text(json.dumps({'package_sha256':digest(a.out),'model_sha256':CONTRACT['model_sha256'],
    'files':files,'scope':'AArch64 userspace bundle, Python 3.10+, separate kernel/image required; GDE1 physical execution unqualified'},indent=2)+'\n')
