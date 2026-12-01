export DESIGN_NAME = kv_npu_sram
export VERILOG_FILES = $(sort $(wildcard $(dir $(DESIGN_CONFIG))rtl/*.v)) \
    $(abspath $(dir $(DESIGN_CONFIG))../kv_attention/rtl/kv_attention.v)
export SYNTH_KEEP_MODULES = kv_attention
export SDC_FILE = $(dir $(DESIGN_CONFIG))constraint.sdc
export ABC_CLOCK_PERIOD_IN_PS = 10000
export DIE_AREA = 0 0 230 230
export CORE_AREA = 7 7 223 223
