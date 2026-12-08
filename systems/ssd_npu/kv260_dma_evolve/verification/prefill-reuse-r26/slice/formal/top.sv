module top #(parameter PAIR=1) (input clk,reset,req_ready,in_valid,out_ready,input [127:0] in_data);
    reg init=0;
    always @(posedge clk) init<=1;
    always @* if(!init) assume(reset);
    gemma_prefill_pair #(.PAIR(PAIR)) dut(.*, .req_valid(),.req_weight(),.req_addr(),.req_beats(),
        .in_ready(),.out_valid(),.out_addr(),.out_data(),.done());
endmodule
