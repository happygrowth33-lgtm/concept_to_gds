create_clock -name core_clk -period 10 [get_ports clk]
set_input_delay -clock core_clk 1 [get_ports {reset cmd_valid cmd_base[*] cmd_pages[*] cmd_query[*] cmd_tag[*] cmd_epoch[*] mem_req_ready mem_rsp_valid mem_rsp_data[*] mem_rsp_error cpl_ready}]
set_output_delay -clock core_clk 1 [all_outputs]
