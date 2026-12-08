#!/bin/bash
# Each mutation breaks one part of the bridge. A bounded run of 34 global steps must find a real counterexample.
cd "$(dirname "$0")"; set -u
run() {
  mkdir -p mut/$1 && sed -E "$2" gemma_head_cdc_bridge.v > mut/$1/gemma_head_cdc_bridge.v
  cmp -s gemma_head_cdc_bridge.v mut/$1/gemma_head_cdc_bridge.v && { echo "$1 NOT-APPLIED"; return; }
  cp bridge_props.vh top.v mut/$1/
  printf '[options]\nmulticlock on\nmode bmc\ndepth 34\n[engines]\nsmtbmc z3\n[script]\nread -formal -sv gemma_head_cdc_bridge.v top.v\nprep -top top\n[files]\ngemma_head_cdc_bridge.v\nbridge_props.vh\ntop.v\n' > mut/$1/m.sby
  (cd mut/$1 && /usr/bin/python3 "$(command -v sby)" -f m.sby > run.log 2>&1)
  echo "$1 $(grep -o 'DONE (.*' mut/$1/run.log) $(grep -m1 'Assert failed' mut/$1/run.log | grep -o 'basecase\|induction') line=$(grep -m1 'Assert failed' mut/$1/run.log | sed 's/.*vh:\([0-9]*\).*/\1/')"
  rm -rf mut/$1/m
}
run ready_ignores_ack   's/!s_busy && s_req == s_ack_s/!s_busy/'
run ready_ignores_busy  's/sys_resetn && !s_busy && /sys_resetn \&\& /'
run payload_not_held    's/begin cmd_hold <= s_cmd_data; s_req <= !s_req; s_busy <= 1; end/begin s_req <= !s_req; s_busy <= 1; end cmd_hold <= s_cmd_data;/'
run retire_ignores_ack  's/head_resetn && h_rreq == h_rack_s/head_resetn/'
run ack_before_take     's/if \(h_cmd_valid && h_cmd_ready\) h_ack <= h_req_s;/h_ack <= h_req_s;/'
run retire_not_held     's/begin retire_hold <= h_retire_data; h_rreq <= !h_rreq; end/begin h_rreq <= !h_rreq; end retire_hold <= h_retire_data;/'
run valid_from_source   's/head_resetn && h_req_s != h_ack/head_resetn \&\& s_req != h_ack/'
