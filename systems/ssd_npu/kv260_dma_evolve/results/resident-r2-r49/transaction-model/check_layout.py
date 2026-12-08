import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import pack

if __name__ == '__main__':
    gguf = Path(sys.argv[1])
    with gguf.open('rb') as f:
        digest = hashlib.file_digest(f, 'sha256').hexdigest()
        assert digest == pack.MODEL
        f.seek(0)
        tensors = pack.directory(f)
        head, = [t for t in tensors if t['name']=='token_embd.weight']
        assert head['shape'] == [640,262144] and head['type'] == 'Q8_0'
        assert all(t['name']!='output.weight' for t in tensors)
        f.seek(head['source_offset'])
        plain = hashlib.sha256(f.read(head['length'])).hexdigest()
        profile = json.loads((HERE.parent/'resident4/profile.json').read_text())
        assert plain == profile['arenas'][2]['sha256']
    with tempfile.TemporaryDirectory() as temp:
        tmp = Path(temp)
        subprocess.run(['c++', '-O3', '-std=c++17', HERE/'layout.cpp', '-o', tmp/'layout'], check=True)
        info = json.loads(subprocess.check_output([tmp/'layout',gguf,str(head['source_offset']),tmp/'packed']))
        with (tmp/'packed').open('rb') as f:
            packed = hashlib.file_digest(f,'sha256').hexdigest()
    print(json.dumps(dict(**info, gguf=digest, original=plain, packed=packed, source_offset=head['source_offset']), indent=2))
