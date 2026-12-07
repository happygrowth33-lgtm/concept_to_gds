"""Export the initialized GELU table from the pinned ggml CPU shared library."""
import ctypes
import hashlib
import json
from pathlib import Path
import struct
import sys

def digest(data):
    return hashlib.sha256(data).hexdigest()
library = Path(sys.argv[1]).resolve()
lib = ctypes.CDLL(str(library))
lib.ggml_cpu_init()
table = list((ctypes.c_uint16*65536).in_dll(lib,'ggml_table_gelu_f16'))
binary = struct.pack('<65536H',*table)
reachable = [v for i,v in enumerate(table) if i & 0x7fff <= 0x4900]
if len(sys.argv)>2:
    Path(sys.argv[2]).write_bytes(binary)
print(json.dumps({'library_sha256':digest(library.read_bytes()),'table_bytes':len(binary),
  'table_le_sha256':digest(binary),'readmemh_sha256':digest(''.join(f'{v:04x}\n' for v in table).encode()),
  'reachable_values':len(reachable),'reachable_le_sha256':digest(struct.pack('<'+str(len(reachable))+'H',*reachable))}))
