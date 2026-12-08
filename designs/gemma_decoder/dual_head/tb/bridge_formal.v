module top(input wire sys_clk, head_clk, sys_resetn, head_resetn, s_cmd_valid, s_retire_ready, h_cmd_ready, h_retire_valid,
           input wire [241:0] s_cmd_data, input wire [124:0] h_retire_data);
    gemma_head_cdc_bridge dut(.*, .s_cmd_ready(), .s_retire_valid(), .s_retire_data(), .h_cmd_valid(), .h_cmd_data(),
                              .h_retire_ready());
endmodule
