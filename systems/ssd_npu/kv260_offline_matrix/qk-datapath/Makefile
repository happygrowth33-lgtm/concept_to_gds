# qk_score_unit: local simulation and Yosys utilization. Vivado is separate
# (vivado/run_ooc.tcl) and is never invoked from here.
SHELL  := /bin/bash
PY     ?= python3
BUILD  ?= build
PS     ?= 4 8
MODES  ?= 0 1 2 3
FRAMES ?= 96
SEED   ?= 1

RTL := rtl/qk_lane.sv rtl/qk_head.sv rtl/qk_fx2fp32.sv rtl/qk_score_unit.sv
TB  := tb/qk_score_unit_tb.sv

.PHONY: all oracle vectors sim verilate lint synth metrics clean
all: oracle sim verilate synth metrics

oracle:
	$(PY) model/qk_oracle.py --selftest

$(BUILD)/vec_p%/meta.hex: tb/gen_vectors.py model/qk_oracle.py
	$(PY) tb/gen_vectors.py --p $* --frames $(FRAMES) --seed $(SEED) --out $(BUILD)/vec_p$*

vectors: $(foreach p,$(PS),$(BUILD)/vec_p$(p)/meta.hex)

sim: vectors
	@set -e -o pipefail; for p in $(PS); do \
	  iverilog -g2012 -Pqk_score_unit_tb.P=$$p -o $(BUILD)/tb_p$$p.vvp $(RTL) $(TB); \
	  for m in $(MODES); do \
	    log=$(BUILD)/sim_iverilog_p$${p}_m$$m.log; \
	    vvp -n $(BUILD)/tb_p$$p.vvp +vecdir=$(BUILD)/vec_p$$p +mode=$$m +seed=$$((100 + m)) | tee $$log; \
	    grep -q "RESULT PASS" $$log; \
	  done; \
	  log=$(BUILD)/sim_iverilog_p$${p}_badlast.log; \
	  vvp -n $(BUILD)/tb_p$$p.vvp +vecdir=$(BUILD)/vec_p$$p +mode=1 +seed=7 +bad_last=1 | tee $$log; \
	  grep -q "RESULT PASS" $$log; \
	done

verilate: vectors
	@set -e -o pipefail; for p in $(PS); do \
	  verilator --binary --timing -Wno-fatal -GP=$$p --top-module qk_score_unit_tb \
	    --Mdir $(BUILD)/vl_p$$p -o tb $(RTL) $(TB) > $(BUILD)/verilator_build_p$$p.log 2>&1; \
	  for m in $(MODES); do \
	    log=$(BUILD)/sim_verilator_p$${p}_m$$m.log; \
	    $(BUILD)/vl_p$$p/tb +vecdir=$(BUILD)/vec_p$$p +mode=$$m +seed=$$((200 + m)) | tee $$log; \
	    grep -q "RESULT PASS" $$log; \
	  done; \
	done

lint:
	verilator --lint-only -Wall -Wno-fatal --top-module qk_score_unit $(RTL)

# Yosys synth_xilinx (UltraScale+ cell library). Pre-placement estimate only.
synth:
	@set -e; mkdir -p $(BUILD); for p in $(PS); do for v in dsp nodsp; do \
	  out=$(BUILD)/yosys_p$${p}_$$v; mkdir -p $$out; \
	  flag=""; if [ $$v = nodsp ]; then flag="-nodsp"; fi; \
	  yosys -q -l $$out/yosys.log -p "read_verilog -sv -D SYNTHESIS $(RTL); \
	    hierarchy -check -top qk_score_unit -chparam P $$p; \
	    synth_xilinx -family xcup -flatten -noclkbuf $$flag; \
	    tee -o $$out/stat.txt stat; tee -o $$out/stat.json stat -json"; \
	  echo "yosys P=$$p $$v done: $$out"; \
	done; done

metrics:
	$(PY) scripts/collect_metrics.py --build $(BUILD) --out results/metrics.json

clean:
	rm -rf $(BUILD)
