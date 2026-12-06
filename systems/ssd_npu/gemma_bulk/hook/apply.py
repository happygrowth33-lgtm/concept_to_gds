"""Patch a disposable copy of the pinned source and config-capable client."""
from pathlib import Path
import shutil
import sys
root,client = map(Path, sys.argv[1:])
cpu = root / "ggml/src/ggml-cpu"
src = cpu / "ggml-cpu.c"
def edit(f, old, new):
    text = f.read_text()
    if text.count(old) != 1:
        raise ValueError(f"unexpected pinned source: {f}: {old}")
    f.write_text(text.replace(old, new))
shutil.copyfile(Path(__file__).with_name("khc_row.h"), cpu / "khc_row.h")
target = "static void ggml_compute_forward_mul_mat_one_chunk("
edit(src, target, '#include "khc_row.h"\n\n' + target)
target = "    // threads with no work simply yield (not sure if it helps)"
edit(src, target, '''    const bool khc = khc_driver && ir0_start == 0 && ne00 == 640 && ne01 == 262144 &&
        ne11 == 1 && num_rows_per_vec_dot == 1 && type == GGML_TYPE_Q8_0 &&
        (!strcmp(src0->name, "token_embd.weight") || !strcmp(src0->name, "output.weight"));

''' + target)
target = "                    vec_dot(ne00, &tmp[ir0 - iir0], (num_rows_per_vec_dot > 1 ? 16 : 0),"
edit(src, target, '''                    if (khc && ir0 == 0) {
                        tmp[0] = khc_row(src0, src0_row, src1_col);
                        continue;
                    }
''' + target)
for line,phase in [('    forward(ctx, &warm, 1);',"warmup"),
                   ('    forward(ctx, prompt.data(), n);',"prefill"),
                   ('    bool eog = false;',"decode")]:
    edit(client, line, '    if (const char* enabled = std::getenv("KHC_ENABLE"); enabled && std::string(enabled) == "1")\n'
         + f'        if (setenv("KHC_PHASE", "{phase}", 1)) throw std::runtime_error("setenv KHC_PHASE");\n' + line)
