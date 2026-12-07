"""Produce the synthesis/simulation source list for gemma_attention_endpoint from worktree RTL."""
import argparse
from pathlib import Path


def prepare(build: Path, extra_defines: list[str] | None = None) -> Path:
    build = Path(build).resolve()
    build.mkdir(parents=True, exist_ok=True)
    here = Path(__file__).resolve().parent
    designs = here.parent
    att = designs / "gemma_gqa_attention/rtl/parallel"
    exp = designs / "kv_exp_neg_f32/rtl"
    fold = designs / "kv_exp_neg_f32_folded/rtl"
    tm = designs / "gemma_tensor_move/rtl"
    includes = [att, exp, exp / "hardfloat", tm]
    files = [
        here / "rtl/gemma_attention_endpoint.sv",
        here / "rtl/gemma_attention_fifo.sv",
        att / "gemma_gqa_attention.sv",
        att / "gqa_lane.sv",
        att / "gqa_fp.sv",
        *sorted((att / "hardfloat").glob("*.v")),
        *sorted((exp / "hardfloat").glob("*.v")),
        *sorted(fold.glob("*.v")),
    ]
    defines = ["GQA_FOLDED_EXP", "GQA_OUTPUT_LOOKAHEAD"]
    if extra_defines:
        defines.extend(d for d in extra_defines if d)
    lines = (
        [f"+define+{d}" for d in defines]
        + [f"+incdir+{p}" for p in includes]
        + [str(f) for f in files]
    )
    out = build / "sources.f"
    out.write_text("\n".join(lines) + "\n")
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("--define", action="append", default=[])
    print(prepare(parser.parse_args().build, parser.parse_args().define))
