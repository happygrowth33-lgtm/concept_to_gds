#!/bin/bash
# Each mutation removes one protection from a copy of the RTL. The inductive proof must fail on each.
cd "$(dirname "$0")"; set -u
run() { # name, sed expression
  mkdir -p mut/$1 && sed -E "$2" orig/gemma_tensor_axi.sv > mut/$1/rtl.sv
  cmp -s orig/gemma_tensor_axi.sv mut/$1/rtl.sv && { echo "$1 NOT-APPLIED"; return; }
  awk '/^endmodule/ { print "`include \"props.vh\"" } { print }' mut/$1/rtl.sv > mut/$1/gemma_tensor_axi_formal.sv
  cp formal/props.vh formal/top.sv mut/$1/
  printf '[options]\nmode prove\ndepth 4\n[engines]\nsmtbmc z3\n[script]\nread -formal -sv gemma_tensor_axi_formal.sv top.sv\nprep -top top\n[files]\ngemma_tensor_axi_formal.sv\ntop.sv\nprops.vh\n' > mut/$1/m.sby
  (cd mut/$1 && /usr/bin/python3 "$(command -v sby)" -f m.sby > run.log 2>&1)
  line=$(grep -m1 "Assert failed" mut/$1/run.log | sed 's/.*props.vh:\([0-9]*\).*/\1/')
  echo "$1 $(grep -o 'DONE (.*' mut/$1/run.log) first-failed-line=${line:-none} step=$(grep -m1 'Assert failed' mut/$1/run.log | grep -o 'basecase\|induction')"
  rm -rf mut/$1/m
}
run no_write_invalidate 's/if \(same0\) valid\[0\]<=0;//'
run no_flush_clear      's/^( *)valid<=0;$/\1valid<=valid;/;t' 
run ignore_flush_on_hit 's/READ_LINES && !line_flush && \(hit0/READ_LINES \&\& (hit0/'
run ignore_cancel       's/!cancelled && !line_flush\) begin/1) begin/'
run ignore_fill_bad     's/!late_last && !fill_bad && /!late_last \&\& /'
run ignore_last_rresp   's/&& m_axi_rresp==0 &&$/\&\&/'
run ignore_frame        's/if \(good_frame && !late_last/if (!late_last/'
run no_victim_clear     's/valid\[next_slot\]<=0;//'
run wrong_line_index    's/data\[\{hit1,mem_addr\[7:4\]\}\]/data[{hit0,mem_addr[7:4]}]/'
run unaligned_line_base 's/use_line \? \{mem_addr\[31:8\],8.d0\}/use_line ? mem_addr/'
run single_rresp        's/rsp_error \|\| m_axi_rresp!=0 \|\| !m_axi_rlast/rsp_error || !m_axi_rlast/'
