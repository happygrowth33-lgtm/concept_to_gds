DESIGN ?= gemma_attention_endpoint
PLATFORM ?= kv260
HERE := $(abspath .)
PROJECT ?= $(shell dirname "$$(git rev-parse --path-format=absolute --git-common-dir)")
BUILD ?= $(PROJECT)/build/kv260-attention-area-candidate/runs/endpoint-check
CASES ?= $(PROJECT)/build/kv260-gemma-dma-evolve/full-attn/designs/gemma_gqa_attention/evidence/cpu-timing/cases
TM := $(HERE)/../gemma_tensor_move/rtl
EXTRA_DEFINES ?=
SBY_ENV ?=

.PHONY: check sources replay formal resources
sources:
	python3 sources.py "$(BUILD)" $(foreach d,$(EXTRA_DEFINES),--define $(d))

check: replay formal resources

replay: sources
	python3 tb/check_cases.py "$(CASES)"
	verilator --cc --exe --build -j 2 -O2 -CFLAGS -std=c++17 -Wno-fatal --top-module gemma_attention_endpoint_tb -f "$(BUILD)/sources.f" "$(TM)/gemma_tensor_axi.sv" "$(HERE)/tb/gemma_attention_endpoint_tb.sv" "$(HERE)/tb/replay.cpp" --Mdir "$(BUILD)/obj" >"$(BUILD)/build.log" 2>&1
	"$(BUILD)/obj/Vgemma_attention_endpoint_tb" "$(CASES)" >"$(BUILD)/replay.json"
	cat "$(BUILD)/replay.json"

formal:
	@mkdir -p "$(BUILD)/fifo-formal"
	yosys -Q -p 'read_verilog -sv -formal $(HERE)/rtl/gemma_attention_fifo.sv; chparam -set ADDR_BITS 2 gemma_attention_fifo; prep -top gemma_attention_fifo; write_smt2 -wires $(BUILD)/fifo-formal/fifo.smt2' >"$(BUILD)/fifo-formal.log" 2>&1
	yosys-smtbmc -s z3 -t 10 "$(BUILD)/fifo-formal/fifo.smt2" >>"$(BUILD)/fifo-formal.log" 2>&1
	yosys-smtbmc -s z3 -t 10 -i "$(BUILD)/fifo-formal/fifo.smt2" >>"$(BUILD)/fifo-formal.log" 2>&1

resources: sources
	yosys -Q -p 'read_verilog -lib -sv -I$(HERE)/../gemma_gqa_attention/rtl/parallel $(HERE)/../gemma_gqa_attention/rtl/parallel/gemma_gqa_attention.sv; read_verilog -sv $(foreach d,$(EXTRA_DEFINES),-D$(d)) -I$(TM) rtl/*.sv; synth_xilinx -family xcup -noiopad -flatten -top gemma_attention_endpoint; check; stat' >"$(BUILD)/transport-synth.log"
