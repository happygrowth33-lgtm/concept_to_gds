`default_nettype none
// Either external reset aborts both sides. Each clock independently clocks in
// three ones after both incoming resets are released. The outside AXI fabric
// must discard its outstanding work as part of the same destructive reset.
module gemma_dual_reset(input wire clk,head_clk,resetn,head_resetn,
                        output wire sys_run,head_run);
    wire release_both=resetn && head_resetn;
    (* ASYNC_REG="TRUE", SHREG_EXTRACT="NO", DONT_TOUCH="TRUE" *) reg [2:0] s_release=0,h_release=0;
    always @(posedge clk or negedge release_both)
        if (!release_both) s_release<=0;
        else s_release<={s_release[1:0],1'b1};
    always @(posedge head_clk or negedge release_both)
        if (!release_both) h_release<=0;
        else h_release<={h_release[1:0],1'b1};
    assign sys_run=s_release[2];
    assign head_run=h_release[2];
endmodule
`default_nettype wire
