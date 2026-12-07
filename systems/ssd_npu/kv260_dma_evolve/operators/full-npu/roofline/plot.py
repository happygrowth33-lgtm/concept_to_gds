"""Draw roofline.png from matrix.json. No new numbers."""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

H = Path(__file__).resolve().parent
d = json.loads((H / "matrix.json").read_text())
mb = d["model_bytes"]
res = d["measured_point"]["cpu_residual_ms"]
x = np.linspace(5.5, 13.6, 200)
series = [
    ("Head only in PL, layers on CPU (current exact contract)", "#257de0", 1e3 / (178260672 / (x * 1e9) * 1e3 + res)),
    ("Full token in PL, context 32", "#f47230", 1e3 / ((mb["all_weights"] + mb["kv_fp16_reread_per_token"]["32"]) / (x * 1e9) * 1e3)),
    ("Full token in PL, context 8,192", "#00b894", 1e3 / ((mb["all_weights"] + mb["kv_fp16_reread_per_token"]["8192"]) / (x * 1e9) * 1e3)),
]
ink, soft, grid = "#191919", "#666666", "#e6e6e6"
fig, ax = plt.subplots(figsize=(9, 5.4), dpi=160)
for name, color, y in series:
    ax.plot(x, y, color=color, lw=2, label=name)
    ax.annotate(f"{y[-1]:.1f}", (x[-1], y[-1]), xytext=(6, 0), textcoords="offset points", va="center", color=ink, fontsize=9)
for rate, text in ((d["measured_point"]["read_rate_GB_s"], "2 ports, measured\n6.75 GB/s"), (12.8, "4 ports, wire ceiling\n12.8 GB/s, not measured")):
    ax.axvline(rate, color=soft, lw=1, ls=(0, (4, 3)))
    ax.text(rate + 0.08, 2.0, text, color=soft, fontsize=8.5, va="bottom")
mp = d["measured_point"]
ax.scatter([mp["read_rate_GB_s"]], [mp["tokens_per_s"]], s=70, facecolor="#ffffff", edgecolor=ink, lw=2, zorder=5)
ax.annotate("Measured on the board: 16.21 tokens/s", (mp["read_rate_GB_s"], mp["tokens_per_s"]), xytext=(12, -12),
            textcoords="offset points", ha="left", va="top", color=ink, fontsize=9)
ax.set_xlim(5.5, 15.2); ax.set_ylim(0, 50)
ax.set_xlabel("PL read rate from DDR (GB/s)", color=ink); ax.set_ylabel("Decode tokens per second, upper bound", color=ink)
ax.set_title("Gemma 3 270M Q8_0 on KV260: read-rate roofline per contract", loc="left", color=ink, fontsize=12, pad=26)
ax.text(0, 1.03, "Lines are calculated upper bounds (bytes per token / read rate). Only the ringed point is measured.",
        transform=ax.transAxes, color=soft, fontsize=8.5)
ax.grid(True, color=grid, lw=0.8); ax.set_axisbelow(True)
for s in ("top", "right"): ax.spines[s].set_visible(False)
for s in ("left", "bottom"): ax.spines[s].set_color(grid)
ax.tick_params(colors=soft)
ax.legend(loc="upper left", frameon=False, fontsize=9, labelcolor=ink)
fig.tight_layout(); fig.savefig(H / "roofline.png")
print("wrote roofline.png")
