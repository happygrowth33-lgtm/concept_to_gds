"""Offline verification of SPN1 software or owner-pinned image manifests."""
from pathlib import Path
import argparse,hashlib,json,re,sys

def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1<<20),b''):h.update(chunk)
    return h.hexdigest()

def verify(manifest):
    data=json.loads(manifest.read_text())
    if data.get('target')!='PRG1+SPN1' or data.get('rtl_commit')!='0a9cfeb':
        raise ValueError('incorrect target or frozen RTL identity')
    for name in ('bitstream','overlay','module','provider','backend'):
        artifact=data[name]
        path=manifest.parent/artifact['file']
        if not re.fullmatch('[a-f0-9]{64}',artifact['sha256']) or digest(path)!=artifact['sha256']:
            raise ValueError(f'{name} digest mismatch')
    return data

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('manifest',type=Path)
    args=parser.parse_args()
    try:verify(args.manifest)
    except (OSError,ValueError,KeyError) as e:sys.exit(str(e))
    print('All five files match the supplied owner-pinned PRG1+SPN1 release manifest.')
