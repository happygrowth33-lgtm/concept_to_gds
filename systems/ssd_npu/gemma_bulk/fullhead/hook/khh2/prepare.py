"""Build the four-port extension over disposable sources carrying the frozen KHH1 hook."""
from pathlib import Path
import shutil
import sys

here = Path(__file__).resolve().parent
cpu = Path(sys.argv[1]) / "ggml/src/ggml-cpu"
mock_out = Path(sys.argv[2])
def rewrite(text, old, new, count=1):
    if text.count(old) != count:
        raise ValueError(f"Unexpected KHH1 source for {old!r}")
    return text.replace(old, new)

for name in ("khh2_user.h", "khh2_merge.h"):
    shutil.copyfile(here / name, cpu / name)
text = (here.parent / "khh_cpu.inc").read_text()
text = rewrite(text, '#include "khh_user.h"', '#include "khh2_merge.h"')
text = rewrite(text, "struct khh_reply", "struct khh2_reply", 3)
text = rewrite(text, '"khh_head_raw"', '"khh2_head_raw"')
begin = text.index("    for (unsigned p=0;p<2;p++)")
end = text.index("    uint16_t dx[20];", begin)
text = text[:begin] + """    unsigned i, j;
    enum khh2_status response=khh2_global_top2(&r,&i,&j);
    if (response!=KHH2_RANKED) {
        if (response==KHH2_INVALID) s->errors++;
        s->fallback++;
        return -1;
    }
""" + text[end:]
text = rewrite(text, "#define KHH_PER 131072\n#define KHH_BEATS 5570603\n", "")
(cpu / "khh_cpu.inc").write_text(text)

mock = (here.parent / "mock.c").read_text()
for old, new, count in [
    ('#include "../khh_user.h"', '#include "khh2_user.h"', 1),
    ("khh_head_raw", "khh2_head_raw", 1),
    ("struct khh_reply", "struct khh2_reply", 1),
    ("p<2", "p<KHH2_REPLY_PORTS", 1),
    ("131072", "KHH2_REPLY_PER_PORT", 4),
    ("5570603", "KHH2_REPLY_BEATS", 1),
]:
    mock = rewrite(mock, old, new, count)
mock_out.write_text(mock)
