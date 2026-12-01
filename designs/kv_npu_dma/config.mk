export DESIGN_NAME = kv_npu_dma
export VERILOG_FILES = $(sort $(wildcard $(dir $(DESIGN_CONFIG))rtl/*.v \
    $(dir $(DESIGN_CONFIG))../kv_npu_sram/rtl/*.v \
    $(dir $(DESIGN_CONFIG))../kv_attention/rtl/*.v))
export SYNTH_KEEP_MODULES = kv_attention kv_npu_sram
export SDC_FILE = $(dir $(DESIGN_CONFIG))constraint.sdc
export ABC_CLOCK_PERIOD_IN_PS = 10000
export DIE_AREA = 0 0 250 250
export CORE_AREA = 7 7 243 243
