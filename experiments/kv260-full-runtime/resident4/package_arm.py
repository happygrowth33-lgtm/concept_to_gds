"""Build the deterministic AArch64 userspace bundle and the kernel source bundle of gde1-ffn4.

Inputs are pinned local Linux ELF files. The tokenizer library and its llama/ggml companions
are the ones the HP2 package ships (same reference.cpp, vocabulary only in physical mode);
the ROM, profile, runtime and driver are this package's own.
"""
import argparse
import gzip
import hashlib
import io
import json
import tarfile
import tempfile
from pathlib import Path
import generate
import rom
from runtime import GEOMETRY, PROFILE, ROM, digest, read_deck, require

HERE = Path(__file__).resolve().parent
DRIVER = ('Makefile', 'gde1_ffn4.c', 'gde1_ffn4.h', 'geometry.h', 'release.h', 'approval.inc', 'command.inc', 'staging.inc')
COMPANIONS = ('libggml-base.so', 'libggml.so', 'libggml-cpu.so', 'libllama.so')


def bundle(path, members):
    with path.open('wb') as raw, gzip.GzipFile(fileobj=raw, filename='', mode='wb', mtime=0) as gz, \
            tarfile.open(mode='w|', fileobj=gz) as tf:
        for name, data in sorted(members.items()):
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o644
            tf.addfile(info, io.BytesIO(data))
    return digest(path)


p = argparse.ArgumentParser(description=__doc__)
for n in ('library', 'companions', 'out', 'driver_out', 'receipt'):
    p.add_argument('--'+n.replace('_', '-'), type=Path, required=True)
a = p.parse_args()
require(generate.releases() == [] or all(r['geometry_sha256'] == GEOMETRY for r in generate.releases()), 'allowlist')
for path, text in ((HERE/'driver/geometry.h', generate.geometry_header()), (HERE/'driver/release.h', generate.release_header())):
    require(path.read_text() == text, f'{path.name} is stale; rerun generate.py')
with tempfile.TemporaryDirectory() as tmp:
    rom.emit(Path(tmp))
    read_deck(Path(tmp)/'deck.json')
    deck = (Path(tmp)/'deck.json').read_bytes()
inputs = {n: (HERE/n).read_bytes() for n in ('runtime.py', 'profile.json', 'release-allowlist.json', 'README.md')}
inputs['deck.json'] = deck
inputs['libresident.so'] = a.library.read_bytes()
with tarfile.open(a.companions) as comp:
    for n in COMPANIONS:
        inputs[n] = comp.extractfile(n).read()
pinned = json.loads((HERE/'release/library-pins.json').read_bytes())
for name, want in pinned.items():
    require(hashlib.sha256(inputs[name]).hexdigest() == want, f'{name} differs from verified AArch64 input')
for name, data in inputs.items():
    if name.endswith('.so') and (data[:6] != b'\x7fELF\x02\x01' or int.from_bytes(data[18:20], 'little') != 183):
        raise ValueError(f'{name} is not an AArch64 ELF')
files = {n: hashlib.sha256(d).hexdigest() for n, d in sorted(inputs.items())}
inputs['SHA256SUMS'] = ''.join(f'{h}  {n}\n' for n, h in files.items()).encode()
driver = {n: (HERE/'driver'/n).read_bytes() for n in DRIVER}
receipt = {'package': PROFILE['package'], 'package_version': PROFILE['package_version'], 'geometry_sha256': GEOMETRY,
           'rom_sha256': ROM['sha256'], 'model_sha256': PROFILE['model_sha256'], 'releases': len(generate.releases()),
           'userspace': {'name': a.out.name, 'sha256': bundle(a.out, inputs), 'files': files},
           'kernel_source': {'name': a.driver_out.name, 'sha256': bundle(a.driver_out, driver),
                             'members': {n: hashlib.sha256(d).hexdigest() for n, d in driver.items()},
                             'build': 'nice -n 19 make -j1 -C /lib/modules/$(uname -r)/build M="$PWD" W=1 modules'},
           'scope': 'AArch64 userspace and driver source; physical commands require a reviewed image in the kernel table.'}
a.receipt.write_text(json.dumps(receipt, indent=2)+'\n')
print(json.dumps(receipt, indent=2))
