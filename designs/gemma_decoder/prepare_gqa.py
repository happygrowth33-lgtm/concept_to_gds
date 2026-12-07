"""Namespace the existing GQA HardFloat profile without changing its arithmetic."""
import argparse
from pathlib import Path
import re


def prepare(output):
    root = Path(__file__).resolve().parents[1]
    attention = root / "gemma_gqa_attention/rtl/parallel"
    exp = root / "kv_exp_neg_f32/rtl/hardfloat"
    folded = root / "kv_exp_neg_f32_folded/rtl"
    files = sorted(attention.glob("*.*")) + sorted((attention / "hardfloat").glob("*.v"))
    files += [exp.parent / 'expf_table.vh']
    files += sorted(folded.glob("*.v")) + sorted(exp.glob("*.v")) + sorted(exp.glob("*.vi"))
    sources = {p.name: p.read_text() for p in files}
    vendor = sorted((attention / "hardfloat").glob("*.v")) + sorted(exp.glob("*.v"))
    names = {
        name for source in vendor
        for name in re.findall(r"\bmodule\s+([A-Za-z_]\w*)\s*(?:#|\()", source.read_text())
    }
    macros = {
        name for source in exp.glob("*.vi")
        for name in re.findall(r"`define[ \t]+([A-Za-z_]\w*)", source.read_text())
    }
    module_names = re.compile(r"\b(?:" + "|".join(sorted(names)) + r")\b")
    macros_ref = re.compile(r"(`)(?:" + "|".join(sorted(macros)) + r")\b")
    macros_def = re.compile(r"(`(?:define|ifdef|ifndef|undef)[ \t]+)(?:" + "|".join(sorted(macros)) + r")\b")
    header_names = re.compile(r'"(HardFloat_[A-Za-z]+\.vi)"')
    output.mkdir()
    for filename, source in sources.items():
        source = module_names.sub(lambda m: "gqa_hf_" + m[0], source)
        source = macros_ref.sub(lambda m: m[1] + "GQA_" + m[0][len(m[1]):], source)
        source = macros_def.sub(lambda m: m[1] + "GQA_" + m[0][len(m[1]):], source)
        source = header_names.sub(lambda m: '"gqa_' + m[1] + '"', source)
        if filename.endswith(".vi"):
            filename = "gqa_" + filename
        (output / filename).write_text(source)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    prepare(parser.parse_args().output)
