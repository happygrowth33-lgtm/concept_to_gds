SHELL := /bin/bash
.DEFAULT_GOAL := all

ROOT := $(CURDIR)
PYTHON := $(ROOT)/.tools/venv/bin/python
ORFS := $(ROOT)/.tools/orfs/flow
BUILD := $(ROOT)/build
DESIGN ?= pulse_counter
PLATFORM ?= nangate45
DESIGN_DIR := $(ROOT)/designs/$(DESIGN)
DESIGN_CONFIG := $(DESIGN_DIR)/config.mk
NUM_CORES ?= 2
ORFS_MAKE := $(shell command -v gmake || command -v make)
RESULTS := $(BUILD)/results/$(PLATFORM)/$(DESIGN)/base
LOGS := $(BUILD)/logs/$(PLATFORM)/$(DESIGN)/base
VERIFY := $(BUILD)/verify/$(DESIGN)
RTL_FILES := $(sort $(wildcard $(DESIGN_DIR)/rtl/*.v))
NANGATE_LIB := $(ORFS)/platforms/nangate45/lib/NangateOpenCellLibrary_typical.lib
CHECK_NETLIST := $(if $(filter gemm_tile:nangate45,$(DESIGN):$(PLATFORM)),netlist-sim)

.PHONY: all setup sim formal gds physical netlist-sim check ready

all: check

setup:
	./scripts/setup.sh

ready:
	@test -x "$(PYTHON)" && test -f "$(ORFS)/Makefile" || { echo "Run make setup first." >&2; exit 1; }

sim: ready
	mkdir -p "$(VERIFY)"
	"$(PYTHON)" "$(DESIGN_DIR)/model.py" > "$(VERIFY)/vectors.txt"
	iverilog -g2012 -s "$(DESIGN)_tb" -o "$(VERIFY)/sim.vvp" \
		$(foreach file,$(RTL_FILES),"$(file)") "$(DESIGN_DIR)/tb/$(DESIGN)_tb.v"
	vvp "$(VERIFY)/sim.vvp" "+vectors=$(VERIFY)/vectors.txt"

formal: ready
	mkdir -p "$(VERIFY)"
	cd "$(DESIGN_DIR)" && yosys -Q -q -l "$(VERIFY)/formal.log" -s formal/prove.ys
	@echo "PASS: formal properties ($(VERIFY)/formal.log)"

gds: ready
	PATH="$(ROOT)/.tools/venv/bin:$$PATH" MAKEFLAGS= "$(ORFS_MAKE)" -C "$(ORFS)" \
		DESIGN_CONFIG="$(DESIGN_CONFIG)" WORK_HOME="$(BUILD)" PLATFORM="$(PLATFORM)" \
		OPENROAD_EXE="$$(command -v openroad)" YOSYS_EXE="$$(command -v yosys)" \
		PYTHON_EXE="$(PYTHON)" KLAYOUT_CMD="$(ROOT)/scripts/stream-gds.py" \
		NUM_CORES="$(NUM_CORES)"

physical: gds
	mkdir -p "$(VERIFY)"
	"$(PYTHON)" scripts/check-gds.py "$(RESULTS)/6_final.gds" "$(DESIGN)" "$(LOGS)" "$(VERIFY)/physical.json"

netlist-sim: ready
	@test "$(PLATFORM)" = nangate45 || { echo "Gate-level models are configured for Nangate45." >&2; exit 1; }
	mkdir -p "$(VERIFY)"
	"$(PYTHON)" "$(DESIGN_DIR)/model.py" --benchmark-only > "$(VERIFY)/netlist-vectors.txt"
	yosys -Q -q -p 'read_liberty -ignore_miss_func -ignore_miss_dir -ignore_miss_data_latch "$(NANGATE_LIB)"; write_verilog -noattr "$(VERIFY)/functional-cells.v"'
	iverilog -g2012 -s "$(DESIGN)_tb" -o "$(VERIFY)/netlist.vvp" \
		"$(VERIFY)/functional-cells.v" "$(RESULTS)/6_final.v" "$(DESIGN_DIR)/tb/$(DESIGN)_tb.v"
	vvp "$(VERIFY)/netlist.vvp" "+vectors=$(VERIFY)/netlist-vectors.txt"

ifneq ($(filter $(DESIGN):$(PLATFORM),kv260_q8_burst:kv260 kv260_hp_bench:kv260 kv260_hp_head:kv260 kv260_hp_head4:kv260),)
check:
	"$(DESIGN_DIR)/check.sh" "$(VERIFY)"
else
check: sim formal
	$(MAKE) physical
	$(if $(CHECK_NETLIST),$(MAKE) $(CHECK_NETLIST))
endif
