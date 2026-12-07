"""Read and bind only the original native lookup tables to a future full-shell payload."""
import argparse,hashlib,json
from pathlib import Path
TABLES={
    'gelu':('gelu/target.bin',131072,'b3975a17289009855950c7c44d48f1ac60111f2db173b8d575e4fdc93adec828','initialized KV260 target library, all 65,536 binary16 input encodings'),
    'rope_local':('tables2048/rope-local.bin',2097152,'22b4bface73d75a46aff3e12b36ee59d017397a082a9ae9f1071717b69fa548e','KV260 Cortex-A53 native local RoPE, 2,048 positions'),
    'rope_global':('tables2048/rope-global.bin',2097152,'06d5143c93bc136c45b721679aaef0fce91bad2d611e7126d5bdfba5524007c9','KV260 Cortex-A53 native global RoPE, 2,048 positions'),
}
def verified(root,override=None):
    payload={}; receipt={}
    for name,(path,length,want,source) in TABLES.items():
        item=(override or {}).get(name,root/path)
        data=item.read_bytes()
        if len(data)!=length or hashlib.sha256(data).hexdigest()!=want:
            raise ValueError(f'unrecognized {name} table')
        payload[name]=data;receipt[name]=dict(bytes=length,sha256=want,source=source)
    return payload,receipt
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);args=p.parse_args()
    print(json.dumps(verified(args.root)[1],indent=2))
