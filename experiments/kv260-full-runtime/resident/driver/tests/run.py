from pathlib import Path
import json,platform,subprocess,sys,tempfile
here=Path(__file__).resolve().parent
with tempfile.TemporaryDirectory() as path:
    tmp=Path(path)
    libs=[]
    if platform.system()=='Darwin':
        inc=tmp/'linux';inc.mkdir()
        (inc/'types.h').write_text('#include <stdint.h>\ntypedef uint32_t __u32;\n#define __aligned_u64 uint64_t __attribute__((aligned(8)))\n')
        (inc/'ioctl.h').write_text('#include <sys/ioctl.h>\n')
    else:
        libs=['-lcrypto']
    subprocess.run(['cc','-std=gnu11','-O1','-g','-Wall','-Wextra','-Werror','-fsanitize=address,undefined','-I'+path,here/'mock.c',*libs,'-o',tmp/'mock'],check=True)
    records=json.loads(Path(sys.argv[1]).read_text())['arenas']
    args=[x['source'] for x in records if x['access']=='read_only']
    assert len(args)==5
    subprocess.run([tmp/'mock',*args],check=True)
