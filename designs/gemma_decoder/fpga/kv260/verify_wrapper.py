"""Check Vivado make_wrapper output declarations against the external fabric ports."""
import re
import sys
from pathlib import Path
def verify(source, expected):
    text=re.sub(r'/\*.*?\*/|//[^\n]*','',source.read_text(),flags=re.S)
    if not re.search(r'\bmodule\s+gemma_resident_wrapper\s*\(',text):
        raise ValueError('expected Verilog gemma_resident_wrapper from make_wrapper')
    actual={}
    for io,msb,lsb,n in re.findall(
            r'\b(input|output|inout)\s+(?:(?:wire|logic|reg)\s+)?(?:\[\s*(\d+)\s*:\s*(\d+)\s*\]\s*)?(\w+)\s*[,;)]',text):
        if msb and int(lsb)!=0:raise ValueError('non-zero least significant bit '+n)
        actual[n]=(io,int(msb)+1 if msb else 1)
    mismatch={n:(expected.get(n),actual.get(n)) for n in sorted(set(actual)|set(expected)) if expected.get(n)!=actual.get(n)}
    if mismatch:raise ValueError('generated BD ports differ: '+str(mismatch))
    print(f'{len(actual)} generated BD port declarations verified')
if __name__=='__main__':
    import json
    expected={n:tuple(v) for n,v in json.loads(Path(sys.argv[2]).read_text()).items()}
    verify(Path(sys.argv[1]),expected)
