"""Deterministic cross-platform PRNG and signed/adversarial QKV tensor generators.

Uses explicit 64-bit SplitMix64 + Box-Muller in IEEE-754 binary64, then quantizes
Q to IEEE-754 binary32 ('<f') and K, V to IEEE-754 binary16 ('<e' / uint16).
Zero external dependencies (pure Python stdlib).
"""

from __future__ import annotations

import array
import math
import struct
from typing import Tuple

MASK64 = 0xFFFFFFFFFFFFFFFF
TWO_PI = 2.0 * math.pi


class SplitMix64:
    """Deterministic 64-bit SplitMix64 generator."""

    __slots__ = ("state",)

    def __init__(self, seed: int) -> None:
        self.state = seed & MASK64

    def next_u64(self) -> int:
        self.state = (self.state + 0x9E3779B97F4A7C15) & MASK64
        z = self.state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK64
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK64
        return (z ^ (z >> 31)) & MASK64

    def next_f64_open01(self) -> float:
        """Uniform float64 strictly in (0, 1)."""
        u = (self.next_u64() >> 11) + 0.5
        return u * (1.0 / 9007199254740992.0)

    def next_uniform(self, lo: float, hi: float) -> float:
        return lo + (hi - lo) * self.next_f64_open01()

    def next_normal_pair(self) -> Tuple[float, float]:
        u1 = self.next_f64_open01()
        u2 = self.next_f64_open01()
        r = math.sqrt(-2.0 * math.log(u1))
        theta = TWO_PI * u2
        return r * math.cos(theta), r * math.sin(theta)


def f64_to_fp16_u16(val: float) -> int:
    """Round float64 to IEEE-754 binary16 uint16 bit pattern (round-to-nearest-even)."""
    if val > 65504.0:
        val = 65504.0
    elif val < -65504.0:
        val = -65504.0
    return struct.unpack("<H", struct.pack("<e", val))[0]


def fp16_u16_to_f32(bits: int) -> float:
    """Exact IEEE-754 binary16 uint16 -> Python float (exact in float32 & float64)."""
    return struct.unpack("<e", struct.pack("<H", bits & 0xFFFF))[0]


def f64_to_f32(val: float) -> float:
    """Round float64 to exact IEEE-754 binary32 value."""
    return struct.unpack("<f", struct.pack("<f", val))[0]


def generate_qkv_case(
    seq_len: int,
    seed: int,
    profile: str = "realistic_signed",
    num_q_heads: int = 4,
    head_dim: int = 256,
) -> Tuple[array.array, array.array, array.array]:
    """Generate deterministic (Q_f32, K_fp16_u16, V_fp16_u16) tensors.

    Shapes:
      Q_f32:      array('f') of length num_q_heads * head_dim (4 * 256 = 1024)
      K_fp16_u16: array('H') of length seq_len * head_dim     (L * 256)
      V_fp16_u16: array('H') of length seq_len * head_dim     (L * 256)
    """
    rng = SplitMix64(seed)

    # Channel scales modeling Gemma RMSNorm + RoPE + outlier channels
    chan_scale = [0.6 + 1.8 * rng.next_f64_open01() for _ in range(head_dim)]
    for d in range(0, head_dim, 32):
        chan_scale[d] *= 3.2  # realistic heavy-tailed channel outlier

    q_arr = array.array("f", [0.0] * (num_q_heads * head_dim))
    k_bytes = bytearray(seq_len * head_dim * 2)
    v_bytes = bytearray(seq_len * head_dim * 2)
    pack_e_into = struct.pack_into

    if profile == "realistic_signed":
        for h in range(num_q_heads):
            head_gain = 0.85 + 0.35 * h
            base = h * head_dim
            for d in range(0, head_dim, 2):
                z0, z1 = rng.next_normal_pair()
                q_arr[base + d] = f64_to_f32(z0 * chan_scale[d] * head_gain)
                q_arr[base + d + 1] = f64_to_f32(z1 * chan_scale[d + 1] * head_gain)

        for t in range(seq_len):
            row_off = t * head_dim * 2
            # Occasional high-affinity semantic anchor tokens
            anchor = (t == (seq_len - 1)) or ((t % 97) == (seed % 97))
            for d in range(0, head_dim, 2):
                k0, k1 = rng.next_normal_pair()
                v0, v1 = rng.next_normal_pair()
                kv0 = k0 * chan_scale[d]
                kv1 = k1 * chan_scale[d + 1]
                if anchor:
                    h_sel = t % num_q_heads
                    kv0 += 0.45 * q_arr[h_sel * head_dim + d]
                    kv1 += 0.45 * q_arr[h_sel * head_dim + d + 1]
                vv0 = v0 * (1.2 + 0.8 * ((d & 7) / 7.0))
                vv1 = v1 * (1.2 + 0.8 * (((d + 1) & 7) / 7.0))
                pack_e_into("<ee", k_bytes, row_off + d * 2, kv0, kv1)
                pack_e_into("<ee", v_bytes, row_off + d * 2, vv0, vv1)

    elif profile == "large_signed_logits":
        # Scaled logits span roughly [-650, +650], far beyond FP32 exp(88.72) overflow!
        for h in range(num_q_heads):
            base = h * head_dim
            for d in range(head_dim):
                sign = 1.0 if (rng.next_u64() & 1) else -1.0
                q_arr[base + d] = f64_to_f32(sign * rng.next_uniform(16.0, 32.0))

        for t in range(seq_len):
            row_off = t * head_dim * 2
            h_ref = t % num_q_heads
            corr = 1.0 if ((t % 7) == 0) else (-1.0 if ((t % 5) == 0) else 0.0)
            for d in range(0, head_dim, 2):
                z0, z1 = rng.next_normal_pair()
                if corr != 0.0:
                    s0 = 1.0 if q_arr[h_ref * head_dim + d] >= 0.0 else -1.0
                    s1 = 1.0 if q_arr[h_ref * head_dim + d + 1] >= 0.0 else -1.0
                    kv0 = corr * s0 * rng.next_uniform(24.0, 48.0) + 4.0 * z0
                    kv1 = corr * s1 * rng.next_uniform(24.0, 48.0) + 4.0 * z1
                else:
                    kv0 = 28.0 * z0
                    kv1 = 28.0 * z1
                v0, v1 = rng.next_normal_pair()
                kv0 = max(-65504.0, min(65504.0, kv0))
                kv1 = max(-65504.0, min(65504.0, kv1))
                vv0 = max(-65504.0, min(65504.0, 12.0 * v0))
                vv1 = max(-65504.0, min(65504.0, 12.0 * v1))
                pack_e_into("<ee", k_bytes, row_off + d * 2, kv0, kv1)
                pack_e_into("<ee", v_bytes, row_off + d * 2, vv0, vv1)

    elif profile in ("late_cliff_rescale", "early_cliff_decay"):
        # Deterministic cliff: early vs final token jumps by >150 logit units
        for h in range(num_q_heads):
            base = h * head_dim
            for d in range(head_dim):
                sign = 1.0 if (((h + d) & 1) == 0) else -1.0
                q_arr[base + d] = f64_to_f32(sign * 8.0)  # sum_d |q_d| = 2048; *0.0625 = 128 * |k|

        start_win = max(0, seq_len - 512)
        for t in range(seq_len):
            row_off = t * head_dim * 2
            if profile == "late_cliff_rescale":
                if t == seq_len - 1:
                    gain = 2.10  # logit ~ +268.8 on final (tail) token
                elif t < start_win + min(16, max(1, seq_len // 2)):
                    gain = 0.90  # logit ~ +115.2 in first tile
                else:
                    gain = -1.20  # logit ~ -153.6 in middle tiles
            else:  # early_cliff_decay
                if t == 0 or t == start_win:
                    gain = 2.10  # logit ~ +268.8 at window/global start
                elif t == seq_len - 1:
                    gain = 1.05  # logit ~ +134.4 at end
                else:
                    gain = -1.25

            for d in range(0, head_dim, 2):
                n0, n1 = rng.next_normal_pair()
                s0 = 1.0 if ((d & 1) == 0) else -1.0
                s1 = -s0
                # Align with head (t % 4) parity; all heads share similar alternating structure
                kv0 = s0 * gain + 0.05 * n0
                kv1 = s1 * gain + 0.05 * n1
                vv0 = (256.0 if t != seq_len - 1 else -192.0) * s0 + 3.0 * n0
                vv1 = (256.0 if t != seq_len - 1 else -192.0) * s1 + 3.0 * n1
                pack_e_into("<ee", k_bytes, row_off + d * 2, kv0, kv1)
                pack_e_into("<ee", v_bytes, row_off + d * 2, vv0, vv1)

    elif profile == "large_signed_values":
        # High dynamic range V in [-2048, +2048] with multi-tile balanced weights
        for h in range(num_q_heads):
            base = h * head_dim
            for d in range(0, head_dim, 2):
                z0, z1 = rng.next_normal_pair()
                q_arr[base + d] = f64_to_f32(1.1 * z0)
                q_arr[base + d + 1] = f64_to_f32(1.1 * z1)

        for t in range(seq_len):
            row_off = t * head_dim * 2
            sign_t = 1.0 if ((t & 1) == 0) else -1.0
            for d in range(0, head_dim, 2):
                k0, k1 = rng.next_normal_pair()
                v0, v1 = rng.next_normal_pair()
                vv0 = max(-2048.0, min(2048.0, sign_t * 950.0 + 420.0 * v0))
                vv1 = max(-2048.0, min(2048.0, -sign_t * 950.0 + 420.0 * v1))
                pack_e_into("<ee", k_bytes, row_off + d * 2, 1.1 * k0, 1.1 * k1)
                pack_e_into("<ee", v_bytes, row_off + d * 2, vv0, vv1)
    else:
        raise ValueError(f"Unknown profile: {profile}")

    k_arr = array.array("H")
    k_arr.frombytes(k_bytes)
    v_arr = array.array("H")
    v_arr.frombytes(v_bytes)
    return q_arr, k_arr, v_arr
