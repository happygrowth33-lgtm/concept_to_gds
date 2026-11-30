export DESIGN_NAME = gemm_tile
export VERILOG_FILES = $(sort $(wildcard $(dir $(DESIGN_CONFIG))rtl/*.v))
export SDC_FILE = $(dir $(DESIGN_CONFIG))constraint.sdc
export ABC_CLOCK_PERIOD_IN_PS = 10000
export DIE_AREA = 0 0 300 300
export CORE_AREA = 8 8 292 292
