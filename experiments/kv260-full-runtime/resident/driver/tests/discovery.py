from pathlib import Path
import hashlib,subprocess,sys,tempfile
here=Path(__file__).resolve().parent
rtl,deck=map(lambda x:Path(x).resolve(),sys.argv[1:])
for p in (rtl,deck/'deck.vh'):
    print(p.name,hashlib.sha256(p.read_bytes()).hexdigest(),flush=True)
with tempfile.TemporaryDirectory() as temp:
    for mask in (0,0x171e):
        exe=Path(temp)/'discovery'
        subprocess.run(['iverilog','-g2012','-s','discovery_tb',f'-Pdiscovery_tb.MASK={mask}',
            '-I',deck,'-o',exe,rtl,here/'discovery_tb.v'],check=True)
        subprocess.run(['vvp',exe],check=True)
