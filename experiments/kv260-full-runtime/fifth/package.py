"""Convert the scalar PRG1 driver's physical resource guard for the combined KHH2/4xB1+B8 image."""
from pathlib import Path
import io,tarfile,sys
base=Path(__file__).resolve().parent.parent/'driver'
out=Path(sys.argv[1]);out.parent.mkdir(exist_ok=True,parents=True)
with tarfile.open(out,'w:gz') as tf:
    for p in sorted(base.iterdir()):
        if not p.is_file():continue
        data=p.read_bytes()
        if p.name=='pfl1.c':
            needle=b'res->start != 0xa0100000'
            assert data.count(needle)==1
            data=data.replace(needle,b'res->start != 0xa0300000')
        info=tarfile.TarInfo('driver/'+p.name);info.size=len(data);info.mode=0o644;tf.addfile(info,io.BytesIO(data))
