create_clock -name core_clk -period 10 [get_ports clk]
set_input_delay -clock core_clk 1 [get_ports {reset in_valid in_query[*] in_vector[*] in_id[*] in_threshold[*] out_ready}]
set_output_delay -clock core_clk 1 [all_outputs]
