"""Compile the resident one-position Gemma schedule to a typed command ROM."""

import argparse
import hashlib
import json
from pathlib import Path

MODEL = "e00cf79514204dfe2f4d6943f277ffea7fd8a4c8e955b4b7a869cfc157694881"
LAYERS = 18
CACHE_BYTES = 108527616
FFN_MATRIX_BYTES = 1392640
FFN_BYTES_PER_LAYER = 3 * FFN_MATRIX_BYTES
# Region seven stays in the seven-base ABI as one unread aligned beat.
RESERVED_ARENA_BYTES = 16

OP = {
    "cache_begin": 1, "embed": 2, "embed_scale": 3, "rms": 4, "quantize": 5,
    "linear": 6, "from_q40": 7, "rope": 8, "qscale": 9, "cache_append": 10,
    "attention": 11, "add": 12, "fused_ffn": 13, "head": 14, "gather": 15, "native_linear": 16, "native_ffn": 17,
}

# Region indices are encoded in the high address nibble. Region zero is absent.
PROJ, COEF, HEAD, SCRATCH, CACHE, ROPE, FUSED = range(1, 8)

SLOT = {
    "res_a": 0x0000, "res_b": 0x1000, "norm": 0x2000, "q8": 0x3000,
    "q": 0x4000, "k": 0x5000, "v": 0x6000, "q_norm": 0x7000,
    "k_norm": 0x8000, "q_rope": 0x9000, "k_rope": 0xA000,
    "q_scaled": 0xB000, "mix": 0xC000, "o": 0xD000,
    "post": 0xE000, "ffn": 0xF000, "q40": 0x10000, "head_result": 0x14000,
    "token": 0x15000,
}
SCRATCH_BYTES = 0x16000


def addr(region, offset=0):
    if not 1 <= region <= 7 or not 0 <= offset < (1 << 28):
        raise ValueError("invalid command address")
    return (region << 28) | offset


def scratch(name, displacement=0):
    return addr(SCRATCH, SLOT[name] + displacement)


def commit_regs(command):
    return "".join(f"{word:08x}" for word in reversed(command["words"])) + "\n"


def compile_model(index, context, exact_body, exact_head, exact_ffn):
    if index["model_sha256"] != MODEL or index["alignment"] != 16:
        raise ValueError("unsupported model lineage")
    tensors = {item["name"]: item for item in index["tensors"]}
    head = tensors["token_embd.weight"]
    if (head["shape"] != [640, 262144] or head["type"] != "Q8_0" or
        head["offset"] != 0 or head["segment"] != "head" or index["aliases"].get("output.weight") != head["name"]):
        raise ValueError("the head layout must be the tied native tensor")
    segments = {item["name"]: item["length"] for item in index["segments"]}
    expected_segments = {"projections": 106536960, "head": 178257920, "vectors": 223744}
    if segments != expected_segments:
        raise ValueError("wrong packed arenas for the qualified model")

    commands = []

    def weight(name, dims, kind):
        tensor = tensors[name]
        region, size = (PROJ, dims[0] // 32 * 34 * dims[1]) if kind == "Q8_0" else (COEF, dims[0] * 4)
        if tensor["shape"] != dims or tensor["type"] != kind or tensor["length"] != size:
            raise ValueError(f"unexpected weights {name}")
        segment = "projections" if region == PROJ else "vectors"
        if tensor["segment"] != segment or tensor["offset"] % 16 or tensor["offset"] + size > segments[segment]:
            raise ValueError(f"out of arena {name}")
        return addr(region, tensor["offset"]), size

    def emit(name, opcode, layer, width, rows, src0=0, src1=0, src2=0,
             dst=0, rd=0, wr=0, head=0):
        commands.append({
            "id": len(commands), "name": name, "layer": layer, "head": head,
            "words": [OP[opcode], (int(layer in (5, 11, 17)) << 16) | (head << 8) | (layer & 0xff),
                      width, rows, src0, src1, src2, dst, rd, wr],
        })

    def normal(name, layer, width, source, gamma, dest, head=0):
        if gamma.startswith("blk."):
            coeff = gamma
        else:
            coeff = f"blk.{layer}.{gamma}" if layer >= 0 else gamma
        address, size = weight(coeff, [width], "F32")
        emit(name, "rms", layer, width, 1, source, address, dst=dest,
             rd=width*4+size, wr=width*4, head=head)

    def quant(name, layer, width, source):
        stride = (width//32*34+15) & ~15
        emit(name, "quantize", layer, width, 1, source, dst=scratch("q8"), rd=width*4, wr=stride)

    def linear(name, layer, width, rows, weight_name, dst):
        address, size = weight(f"blk.{layer}.{weight_name}", [width, rows], "Q8_0")
        stride = (width//32*34+15) & ~15
        if exact_body:
            emit(name, "native_linear", layer, width, rows, scratch("q8"), address,
                 dst=dst, rd=stride+size, wr=rows*4)
        else:
            emit(name, "linear", layer, width, rows, scratch("q8"), address, dst=scratch("q40"),
                 rd=stride+size, wr=rows*8)
            emit(f"{name}_fp32", "from_q40", layer, rows, 1, scratch("q40"), dst=dst,
                 rd=rows*8, wr=rows*4)

    emit("cache_begin", "cache_begin", -1, 0, 0, addr(CACHE))
    emit("embedding", "embed", -1, 640, 262144, addr(HEAD), dst=scratch("norm"),
         rd=688, wr=2560)
    emit("embedding_scale", "embed_scale", -1, 640, 1, scratch("norm"), dst=scratch("res_a"),
         rd=2560, wr=2560)

    for layer in range(LAYERS):
        normal("attention_rms", layer, 640, scratch("res_a"), "attn_norm.weight", scratch("norm"))
        quant("attention_quantize", layer, 640, scratch("norm"))
        linear("q_proj", layer, 640, 1024, "attn_q.weight", scratch("q"))
        linear("k_proj", layer, 640, 256, "attn_k.weight", scratch("k"))
        linear("v_proj", layer, 640, 256, "attn_v.weight", scratch("v"))
        for head in range(4):
            offset = head * 1024
            normal("q_rms", layer, 256, scratch("q", offset), "attn_q_norm.weight",
                   scratch("q_norm", offset), head=head)
            emit("q_rope", "rope", layer, 256, 1, scratch("q_norm", offset), addr(ROPE),
                 dst=scratch("q_rope", offset), rd=2048, wr=1024, head=head)
            emit("q_scale", "qscale", layer, 256, 1, scratch("q_rope", offset),
                 dst=scratch("q_scaled", offset), rd=1024, wr=1024, head=head)
        normal("k_rms", layer, 256, scratch("k"), "attn_k_norm.weight", scratch("k_norm"))
        emit("k_rope", "rope", layer, 256, 1, scratch("k_norm"), addr(ROPE), dst=scratch("k_rope"),
             rd=2048, wr=1024)
        emit("kv_append", "cache_append", layer, 256, 1, scratch("k_rope"), scratch("v"), addr(CACHE),
             rd=2048, wr=1024)
        emit("causal_gqa", "attention", layer, 256, 4, scratch("q_scaled"), addr(CACHE),
             dst=scratch("mix"), rd=4096, wr=4096)
        quant("o_quantize", layer, 1024, scratch("mix"))
        linear("o_proj", layer, 1024, 640, "attn_output.weight", scratch("o"))
        normal("attention_post_rms", layer, 640, scratch("o"), "post_attention_norm.weight", scratch("post"))
        emit("attention_residual", "add", layer, 640, 1, scratch("res_a"), scratch("post"),
             dst=scratch("res_b"), rd=5120, wr=2560)
        normal("ffn_rms", layer, 640, scratch("res_b"), "ffn_norm.weight", scratch("norm"))
        quant("ffn_quantize", layer, 640, scratch("norm"))
        gate, up, down = (weight(f"blk.{layer}.ffn_{item}.weight", dims, "Q8_0")[0]
                          for item, dims in (("gate", [640, 2048]), ("up", [640, 2048]), ("down", [2048, 640])))
        if exact_ffn:
            # The four-port engine reads the packed projection arena in place:
            # src1 is gate immediately followed by up, src2 is down.
            if up != gate + FFN_MATRIX_BYTES or not (down + FFN_MATRIX_BYTES <= gate or up + FFN_MATRIX_BYTES <= down):
                raise ValueError(f"layer {layer} gate/up are not adjacent in the projection arena")
            emit("native_gate_up_geglu_down", "native_ffn", layer, 640, 640, scratch("q8"),
                 gate, down, dst=scratch("ffn"), rd=688+FFN_BYTES_PER_LAYER, wr=2560)
        else:
            emit("gate_up_geglu_down", "fused_ffn", layer, 640, 640, scratch("q8"),
                 addr(FUSED, layer*FFN_BYTES_PER_LAYER), dst=scratch("q40"),
                 rd=688+FFN_BYTES_PER_LAYER, wr=5120)
            emit("ffn_fp32", "from_q40", layer, 640, 1, scratch("q40"), dst=scratch("ffn"), rd=5120, wr=2560)
        normal("ffn_post_rms", layer, 640, scratch("ffn"), "post_ffw_norm.weight", scratch("post"))
        emit("ffn_residual", "add", layer, 640, 1, scratch("res_b"), scratch("post"),
             dst=scratch("res_a"), rd=5120, wr=2560)

    tail = len(commands)
    normal("output_rms", -1, 640, scratch("res_a"), "output_norm.weight", scratch("norm"))
    quant("output_quantize", -1, 640, scratch("norm"))
    if exact_head:
        emit("vocabulary_head_gather", "head", -1, 640, 262144, scratch("q8"), addr(HEAD),
             dst=scratch("token"), rd=688+segments["head"], wr=4)
    else:
        emit("vocabulary_head", "head", -1, 640, 262144, scratch("q8"), addr(HEAD),
             dst=scratch("head_result"), rd=688+segments["head"], wr=192)
        emit("greedy_gather", "gather", -1, 640, 262144, scratch("head_result"), dst=scratch("token"), rd=192, wr=4)
    return {
        "model_sha256": MODEL,
        "arena_bytes": [segments["projections"], segments["vectors"], segments["head"],
                        SCRATCH_BYTES, CACHE_BYTES, context * 2 * 1024,
                        RESERVED_ARENA_BYTES if exact_ffn else LAYERS * FFN_BYTES_PER_LAYER],
        "rope_positions": context,
        "profile_id": (1 << 24) | (context << 8) | int(exact_body) | (int(exact_head) << 1) | (int(exact_ffn) << 2),
        "warmup_last_command": tail - 1,
        "last_command": len(commands) - 1,
        "ops": commands,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tensor_directory", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--context", type=int, default=256, choices=(256, 2048))
    parser.add_argument("--exact-body", action="store_true")
    parser.add_argument("--exact-head", action="store_true")
    parser.add_argument("--exact-ffn", action="store_true")
    args = parser.parse_args()
    source = args.tensor_directory.read_bytes()
    plan = compile_model(json.loads(source), args.context, args.exact_body, args.exact_head, args.exact_ffn)
    plan["tensor_directory_sha256"] = hashlib.sha256(source).hexdigest()
    args.out.mkdir()
    selector = "\n".join(f"    localparam [31:0] ARENA_{i}_BYTES = 32'd{size};"
                         for i, size in enumerate(plan["arena_bytes"], 1))
    (args.out / "deck.vh").write_text(
        f"    localparam [9:0] LAST_COMMAND = 10'd{plan['last_command']};\n"
        f"    localparam [9:0] WARMUP_LAST = 10'd{plan['warmup_last_command']};\n"
        f"    localparam [15:0] MAX_POSITION = 16'd{plan['rope_positions']};\n"
        f"    localparam [31:0] PROFILE_ID = 32'h{plan['profile_id']:08x};\n"
        + selector + "\n"
    )
    (args.out / "deck.hex").write_text("".join(commit_regs(row) for row in plan["ops"]))
    plan["rom_sha256"] = hashlib.sha256((args.out / "deck.hex").read_bytes()).hexdigest()
    (args.out / "deck.json").write_text(json.dumps(plan, indent=2) + "\n")
    print(f"Compiled {len(plan['ops'])} descriptors for {LAYERS} layers")


if __name__ == "__main__":
    main()
