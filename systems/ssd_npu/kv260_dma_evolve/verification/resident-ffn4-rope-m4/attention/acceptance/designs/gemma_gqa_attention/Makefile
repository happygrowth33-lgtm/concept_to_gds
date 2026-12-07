DESIGN ?= gemma_gqa_attention
PLATFORM ?= kv260
HERE := $(abspath .)
PROJECT ?= $(shell dirname "$$(git rev-parse --path-format=absolute --git-common-dir)")
BUILD ?= $(PROJECT)/build/kv260-attention-area-candidate/runs/gqa-check
CASES ?= $(PROJECT)/build/kv260-gemma-dma-evolve/full-attn/designs/gemma_gqa_attention/evidence/cpu-timing/cases
HOLDOUT_CASES ?= $(PROJECT)/build/kv260-gemma-dma-evolve/full-attn/designs/gemma_gqa_attention/evidence/r7cases
PHYSICAL_CASES ?= $(PROJECT)/build/kv260-gemma-dma-evolve/full-attn/designs/gemma_gqa_attention/evidence/claudephysical
EXPF_RTL ?= $(HERE)/../kv_exp_neg_f32/rtl
FOLDED_RTL ?= $(HERE)/../kv_exp_neg_f32_folded/rtl
EXTRA_DEFINES ?=

RTL_SRCS := $(HERE)/rtl/parallel/gemma_gqa_attention.sv \
            $(HERE)/rtl/parallel/gqa_lane.sv \
            $(HERE)/rtl/parallel/gqa_fp.sv \
            $(wildcard $(HERE)/rtl/parallel/hardfloat/*.v) \
            $(wildcard $(EXPF_RTL)/hardfloat/*.v) \
            $(wildcard $(FOLDED_RTL)/*.v)

RTL_INCS := -I$(HERE)/rtl/parallel -I$(EXPF_RTL) -I$(EXPF_RTL)/hardfloat \
            -DGQA_FOLDED_EXP -DGQA_OUTPUT_LOOKAHEAD $(foreach d,$(EXTRA_DEFINES),-D$(d))

.PHONY: check formal-check build-sim faults-check mask-check model-check a53-check holdout-check

check: formal-check faults-check mask-check model-check a53-check

formal-check:
	@mkdir -p "$(BUILD)/formal-4lane" "$(BUILD)/formal-2lane"
	yosys -Q -p 'read_verilog -sv -formal -DGQA_OUTPUT_LOOKAHEAD -I$(HERE)/rtl/parallel $(HERE)/formal/control_check.sv $(HERE)/rtl/parallel/gemma_gqa_attention.sv; prep -top gemma_gqa_attention; write_smt2 -wires $(BUILD)/formal-4lane/model.smt2' >"$(BUILD)/formal-4lane.log" 2>&1
	yosys-smtbmc -s z3 -t 8 "$(BUILD)/formal-4lane/model.smt2" >>"$(BUILD)/formal-4lane.log" 2>&1
	yosys-smtbmc -s z3 -t 8 -i "$(BUILD)/formal-4lane/model.smt2" >>"$(BUILD)/formal-4lane.log" 2>&1
	yosys -Q -p 'read_verilog -sv -formal -DGQA_OUTPUT_LOOKAHEAD -DGQA_TWO_LANE_SHARE -I$(HERE)/rtl/parallel $(HERE)/formal/control_check.sv $(HERE)/rtl/parallel/gemma_gqa_attention.sv; prep -top gemma_gqa_attention; write_smt2 -wires $(BUILD)/formal-2lane/model.smt2' >"$(BUILD)/formal-2lane.log" 2>&1
	yosys-smtbmc -s z3 -t 8 "$(BUILD)/formal-2lane/model.smt2" >>"$(BUILD)/formal-2lane.log" 2>&1
	yosys-smtbmc -s z3 -t 8 -i "$(BUILD)/formal-2lane/model.smt2" >>"$(BUILD)/formal-2lane.log" 2>&1

build-sim:
	@mkdir -p "$(BUILD)"
	verilator -CFLAGS "-std=c++17 -DGQA_COUNTERS" -Wno-fatal -O2 --cc --exe --build -j 2 \
		--Mdir "$(BUILD)/obj-sim" --top-module gemma_gqa_attention \
		$(RTL_INCS) $(RTL_SRCS) "$(HERE)/tb/sim.cpp" >"$(BUILD)/build-sim.log" 2>&1
	verilator -CFLAGS "-std=c++17 -DGQA_COUNTERS" -Wno-fatal -O2 --cc --exe --build -j 2 \
		--Mdir "$(BUILD)/obj-faults" --top-module gemma_gqa_attention \
		$(RTL_INCS) $(RTL_SRCS) "$(HERE)/tb/faults.cpp" >"$(BUILD)/build-faults.log" 2>&1

faults-check: build-sim
	"$(BUILD)/obj-faults/Vgemma_gqa_attention" | tee "$(BUILD)/faults.log"

mask-check: build-sim
	python3 "$(HERE)/model/mask_controls.py" "$(BUILD)/mask-cases"
	"$(BUILD)/obj-sim/Vgemma_gqa_attention" "$(BUILD)/mask-cases" "$(BUILD)/mask-cases/list.txt" 0 "$(BUILD)/mask-out" ".gold" >"$(BUILD)/mask-mode0.csv"
	"$(BUILD)/obj-sim/Vgemma_gqa_attention" "$(BUILD)/mask-cases" "$(BUILD)/mask-cases/list.txt" 1 "$(BUILD)/mask-out" ".gold" >"$(BUILD)/mask-mode1.csv"

model-check: build-sim
	python3 "$(HERE)/model.py" generate-tests "$(BUILD)/model-cases"
	"$(BUILD)/obj-sim/Vgemma_gqa_attention" "$(BUILD)/model-cases" "$(BUILD)/model-cases/list.txt" 0 "$(BUILD)/model-out" ".gold" >"$(BUILD)/model-mode0.csv"
	"$(BUILD)/obj-sim/Vgemma_gqa_attention" "$(BUILD)/model-cases" "$(BUILD)/model-cases/list.txt" 1 "$(BUILD)/model-out" ".gold" >"$(BUILD)/model-mode1.csv"

a53-check: build-sim
	"$(BUILD)/obj-sim/Vgemma_gqa_attention" "$(CASES)" "$(CASES)/list.txt" 0 "-" ".gold" >"$(BUILD)/a53-mode0.csv"
	"$(BUILD)/obj-sim/Vgemma_gqa_attention" "$(CASES)" "$(CASES)/list.txt" 1 "-" ".gold" >"$(BUILD)/a53-mode1.csv"

holdout-check: build-sim
	"$(BUILD)/obj-sim/Vgemma_gqa_attention" "$(PHYSICAL_CASES)" "$(PHYSICAL_CASES)/list.txt" 0 "-" ".fma" >"$(BUILD)/physical-mode0.csv"
	"$(BUILD)/obj-sim/Vgemma_gqa_attention" "$(PHYSICAL_CASES)" "$(PHYSICAL_CASES)/list.txt" 1 "-" ".fma" >"$(BUILD)/physical-mode1.csv"
	"$(BUILD)/obj-sim/Vgemma_gqa_attention" "$(HOLDOUT_CASES)" "$(HOLDOUT_CASES)/list.txt" 0 "-" ".fma" >"$(BUILD)/r7-all-mode0.csv"
	"$(BUILD)/obj-sim/Vgemma_gqa_attention" "$(HOLDOUT_CASES)" "$(HOLDOUT_CASES)/list.txt" 1 "-" ".fma" >"$(BUILD)/r7-all-mode1.csv"
