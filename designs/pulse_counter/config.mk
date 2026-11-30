export DESIGN_NAME = pulse_counter
export VERILOG_FILES = $(dir $(DESIGN_CONFIG))rtl/pulse_counter.v
export SDC_FILE = $(dir $(DESIGN_CONFIG))constraint.sdc
export ABC_CLOCK_PERIOD_IN_PS = 10000
export DIE_AREA = 0 0 48 48
export CORE_AREA = 4 4 44 44
