#!/bin/bash
# usage: make_tree.sh <orig|q8p2|tier1|full> <dest>
# Copies the parts of the R39 bench tree that its build uses (read-only source) into <dest>, then
# substitutes drop-in modules from ../head200-ready under their original module names.
#   orig  no substitution
#   q8p2  gemma_q8_exact_p2 only
#   tier1 gemma_ffn_bridge_p2, pfl_fused_input_fast_r, legality head (legal2); ORIGINAL gemma_q8_exact
#   full  gemma_q8_exact_p2, gemma_ffn_bridge_p2, pfl_fused_input_fast_r, legality head (legal2)
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); v=$1; dest=$2
R=$here/../../../kv260-gemma-dma-evolve/head-axi-absolute-r39; C=$here/../head200-ready
[ ! -e "$dest" ]; mkdir -p "$dest/designs/kv260_live_prefill/rtl"
for d in gemma_q8_exact gemma_fused_ffn gemma_resident_head gemma_decoder gemma_tensor_move; do cp -R "$R/designs/$d" "$dest/designs/"; done
cp "$R/designs/kv260_live_prefill/rtl/kv_hp_reader.v" "$dest/designs/kv260_live_prefill/rtl/"
rm -rf "$dest/designs/gemma_decoder/dual_head/tb/__pycache__"
git -C "$R" rev-parse HEAD > "$dest/R39-COMMIT"; git -C "$R" status --short > "$dest/R39-STATUS"
# extra clock points for the break-even question (hypothetical frequencies, same phase rule not implied)
python3 - "$dest/designs/gemma_decoder/dual_head/tb/absolute_sweep.py" <<'PY'
import sys, pathlib
p = pathlib.Path(sys.argv[1]); s = p.read_text()
a = 'CLOCKS={"single":(8000,0),"dual166":(6000,1177),"dual200":(5000,731)}'; assert a in s
p.write_text(s.replace(a, 'CLOCKS={"single":(8000,0),"dual166":(6000,1177),"dual182":(5500,911),"dual200":(5000,731),"dual222":(4500,653),"dual250":(4000,577)}'))
PY
if [ $v = q8p2 ] || [ $v = full ]; then
  sed 's/module gemma_q8_exact_p2/module gemma_q8_exact/' "$C/gemma_q8_exact_p2.sv" > "$dest/designs/gemma_q8_exact/rtl/gemma_q8_exact.sv"
fi
if [ $v = full ] || [ $v = tier1 ]; then
  sed 's/gemma_ffn_bridge_p2/gemma_ffn_bridge/; s/gemma_ffn_fp32_bridge_p2/gemma_ffn_fp32_bridge/' "$C/gemma_ffn_bridge_p2.sv" > "$dest/designs/gemma_fused_ffn/rtl/gemma_ffn_bridge.sv"
  sed 's/pfl_fused_input_fast_r/pfl_fused_input/' "$C/pfl_fused_input_fast_r.v" > "$dest/designs/gemma_fused_ffn/rtl/pfl_fused_input.v"
  sed 's/module gemma_resident_head_legal2/module gemma_resident_head/' "$C/gemma_resident_head_legal2.sv" > "$dest/designs/gemma_resident_head/rtl/gemma_resident_head.sv"
fi
(cd "$dest" && find designs -type f \( -name "*.sv" -o -name "*.v" -o -name "*.svh" -o -name "*.vi" -o -name "*.cpp" -o -name "*.hpp" -o -name "*.py" -o -name "*.sh" \) | sort | xargs shasum -a 256) > "$dest/TREE-SHA256"
