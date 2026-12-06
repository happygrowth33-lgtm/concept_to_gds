create_clock -name core_clk -period 5.000 [get_ports clk]
set_property HD.CLK_SRC BUFGCE_X0Y76 [get_ports clk]
