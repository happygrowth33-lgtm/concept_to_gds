"""Compile the production command, staging and approval logic against a register double and run it.

usage: python3 tests/run.py PRIVATE/arenas.json   (output of ../pack_arenas.py)
Built twice: with the committed (empty) release table, and with a synthetic one-entry
table that exists only in the second test binary.
"""
from pathlib import Path
import json, platform, subprocess, sys, tempfile
here = Path(__file__).resolve().parent
with tempfile.TemporaryDirectory() as path:
    tmp = Path(path)
    libs = []
    if platform.system() == 'Darwin':
        inc = tmp/'linux'; inc.mkdir()
        (inc/'types.h').write_text('#include <stdint.h>\ntypedef uint32_t __u32;\ntypedef uint8_t __u8;\n'
                                   '#define __aligned_u64 uint64_t __attribute__((aligned(8)))\n')
        (inc/'ioctl.h').write_text('#include <sys/ioctl.h>\n')
    else:
        libs = ['-lcrypto']
    records = json.loads(Path(sys.argv[1]).read_text())['arenas']
    args = [x['source'] for x in records if x['access'] == 'read_only']
    assert len(args) == 4 and not any('source' in x for x in records if x['access'] != 'read_only')
    for name, define in (('production', []), ('synthetic', ['-DGD4_TEST_RELEASE'])):
        subprocess.run(['cc', '-std=gnu11', '-O1', '-g', '-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined',
                        *define, '-I'+path, here/'mock.c', *libs, '-o', tmp/name], check=True)
        subprocess.run([tmp/name, *args], check=True)
