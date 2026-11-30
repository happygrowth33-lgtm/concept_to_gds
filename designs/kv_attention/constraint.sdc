create_clock -name core_clk -period 10 [get_ports clk]
set_input_delay -clock core_clk 1 [get_ports {reset req_valid req_tag[*] req_epoch[*] req_pages[*] req_query[*] page_valid page_tag[*] page_epoch[*] page_index[*] page_mask[*] page_keys[*] page_values[*] out_ready}]
set_output_delay -clock core_clk 1 [all_outputs]
