// Interface abstraction for proving only front-end protocol properties.
// Outputs are unconstrained, including an unsolicited result and arbitrary lane stalls.
module gemma_q8_exact (
    input clk,rst,in_valid,in_last, input [271:0] weight_block,activation_block,
    output in_ready,out_valid, input out_ready, output [31:0] out_f32
);
    (* anyseq *) reg free_ready, free_valid;
    (* anyseq *) reg [31:0] free_f32;
    assign in_ready=free_ready;
    assign out_valid=free_valid;
    assign out_f32=free_f32;
endmodule
