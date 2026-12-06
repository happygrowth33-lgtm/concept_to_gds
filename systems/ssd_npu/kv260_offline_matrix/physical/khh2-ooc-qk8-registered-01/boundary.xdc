
        create_clock -name core_clk -period 5.000 [get_ports clk]
        set_input_delay -clock [get_clocks core_clk] -min 0.000 [get_ports -filter {DIRECTION == IN && NAME != clk}]
        set_input_delay -clock [get_clocks core_clk] -max 0.500 [get_ports -filter {DIRECTION == IN && NAME != clk}]
        set_output_delay -clock [get_clocks core_clk] -min 0.000 [get_ports -filter {DIRECTION == OUT}]
        set_output_delay -clock [get_clocks core_clk] -max 0.500 [get_ports -filter {DIRECTION == OUT}]
    
set_property HD.CLK_SRC BUFGCE_X0Y76 [get_ports clk]
