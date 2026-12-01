create_clock -name core_clk -period 10 [get_ports clk]
set_input_delay -clock core_clk 1 [get_ports {reset bus_req_valid bus_write bus_addr[*] bus_wdata[*] bus_rsp_ready}]
set_output_delay -clock core_clk 1 [all_outputs]
