"""Stage immutable inputs for a single Vivado job and retrieve even rejected runs."""
import argparse, hashlib, json, os, pathlib, shutil, subprocess, tarfile, time

parser = argparse.ArgumentParser()
parser.add_argument('dest', type=pathlib.Path)
parser.add_argument('script', type=pathlib.Path)
parser.add_argument('--rtl-dir', type=pathlib.Path)
parser.add_argument('tcl_args', nargs='+')
args = parser.parse_args()
dest = args.dest.resolve()
dest.mkdir(parents=False, exist_ok=False)
src, out = dest/'source', dest/'out'
src.mkdir()
out.mkdir()
shutil.copy2(args.script, src/'run.tcl')
if args.rtl_dir is not None:
    (src/'rtl').mkdir()
    paths = sorted(list(args.rtl_dir.glob('*.v')) + list(args.rtl_dir.glob('*.sv')))
    if not paths:
        raise ValueError('no RTL')
    for p in paths:
        shutil.copy2(p,src/'rtl'/p.name)
def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1048576), b''):
            h.update(block)
    return h.hexdigest()
with (src/'inputs.sha256').open('w') as f:
    for p in sorted([p for p in src.rglob('*') if p.is_file() and p.name != 'inputs.sha256']):
        print(sha(p), ' ', p.relative_to(src), sep='', file=f)
with tarfile.open(dest/'source.tar','w') as t:
    t.add(src,arcname='.',recursive=True)
base=['limactl','shell','vivado-kv260','--','nerdctl','exec']
box='vivado-kv260-tools'
remote='/opt/vivado-installer/'+dest.name
subprocess.run(base+[box,'mkdir',remote],check=True)
with (dest/'source.tar').open('rb') as f:
    subprocess.run(base+['-i','-w',remote,box,'tar','-xf','-'],stdin=f,check=True)
subprocess.run(base+['-w',remote,box,'sha256sum','-c','inputs.sha256'],check=True)
launch='''set -eu
mkdir out
cd out
ulimit -c 0
export LD_PRELOAD=/lib/x86_64-linux-gnu/libudev.so.1
export PATH=/tools/Xilinx/Vivado/2022.2/bin:$PATH
vivado -mode batch -nojournal -log vivado.log -source ../run.tcl -tclargs "$@" >stdout.log 2>&1
if test -f selected.bit; then
 echo 'all: { [destination_device = pl] selected.bit }' > firmware.bif
 bootgen -arch zynqmp -image firmware.bif -process_bitstream bin > bootgen.log 2>&1
fi
'''
start=time.time()
ret=subprocess.run(base+['-w',remote,box,'/var/tmp/khh2-tini','-s','--','bash','-c',launch,'--',*args.tcl_args]).returncode
with (dest/'outputs.tar').open('wb') as f:
    subprocess.run(base+['-w',remote+'/out',box,'bash','-c',
        'find . -maxdepth 1 -type f ! -name "*.dcp" ! -name "*.jou" -print0 | tar -cf - --null -T -'],stdout=f,check=True)
with tarfile.open(dest/'outputs.tar') as t:
    t.extractall(path=out,filter='data')
with (out/'artifacts.sha256').open('w') as f:
    for p in sorted(p for p in out.iterdir() if p.name!='artifacts.sha256'):
        print(sha(p),' ',p.name,sep='',file=f)
(dst:=dest/'job.json').write_text(json.dumps({'returncode':ret,'elapsed_s':time.time()-start,'top_or_checkpoint':args.tcl_args,'source_tar_sha256':sha(dest/'source.tar')},indent=2)+'\n')
print(dst.read_text())
raise SystemExit(ret)
