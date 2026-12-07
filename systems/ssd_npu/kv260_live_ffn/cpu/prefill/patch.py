"""Instrument a disposable copy of the exact KHH1 backend; fail closed on source changes."""
from hashlib import sha256
from pathlib import Path
import shutil, sys
cpu = Path(sys.argv[1]) / "ggml/src/ggml-cpu"
path = cpu / "ggml-cpu.c"
assert sha256(path.read_bytes()).hexdigest() == "3644960814ada2014776e53888e029d8cb837674e5664a4d687ee113b671e557"
text = path.read_text()
def replace(old, new):
    global text
    assert text.count(old) == 1, old
    text = text.replace(old, new)
replace('#include "khh_cpu.inc"', '#include "khh_cpu.inc"\n#include "ffn_profile.inc"')
replace("        ggml_compute_forward(&params, node);",
        "        ffn_enter(&params,node);\n        ggml_compute_forward(&params, node);\n        ffn_exit();")
old = "    if (src1->type != vec_dot_type) {\n        char * wdata = params->wdata;"
old = "UseGgmlGemm1:;\n#endif\n\n"+old
replace(old,old+"\n        if(ffn_active) ffn_active->q_begin=ffn_now();")
old = "    #endif\n    }\n\n    if (ith == 0) {\n        // Every thread starts at ith"
replace(old,old.replace("    }\n\n", "        if(ffn_active) ffn_active->q_end=ffn_now();\n    }\n\n"))
old = "    ggml_barrier(params->threadpool);\n\n    // Consumer is a private scalar"
replace(old,old.replace("\n\n","\n    if(ffn_active) ffn_active->dot_begin=ffn_now();\n\n"))
path.write_text(text)
shutil.copyfile(Path(__file__).with_name("profile.inc"), cpu / "ffn_profile.inc")
