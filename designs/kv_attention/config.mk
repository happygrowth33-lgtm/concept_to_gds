export DESIGN_NAME = kv_attention
export VERILOG_FILES = $(sort $(wildcard $(dir $(DESIGN_CONFIG))rtl/*.v))
export SDC_FILE = $(dir $(DESIGN_CONFIG))constraint.sdc
export ABC_CLOCK_PERIOD_IN_PS = 10000
export DIE_AREA = 0 0 180 180
export CORE_AREA = 6 6 174 174
