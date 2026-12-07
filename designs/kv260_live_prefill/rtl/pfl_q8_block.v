`timescale 1ns / 1ps
`default_nettype none

// Exact signed 8-bit dot product of 32 lanes, preserved verbatim in arithmetic
// and pipeline depth (3 stages, II=1) from offline-matrix/projections/rtl/pfl_q8_block.v.
module pfl_q8_block (
    input  wire         clk,
    input  wire         resetn,
    input  wire         in_valid,
    output wire         in_ready,
    input  wire [255:0] weights,
    input  wire [255:0] activations,
    output wire         out_valid,
    input  wire         out_ready,
    output wire [127:0] partials
);
    reg [2:0] valid;
    wire advance = !valid[2] || out_ready;
    assign in_ready = advance;
    assign out_valid = valid[2];

    reg signed [15:0] product [0:31];
    reg signed [16:0] pair    [0:15];
    reg signed [31:0] partial [0:3];
    integer i;

    function automatic signed [31:0] extend;
        input signed [16:0] value;
        begin
            extend = {{15{value[16]}}, value};
        end
    endfunction

    always @(posedge clk) begin
        if (!resetn)
            valid <= 3'b000;
        else if (advance)
            valid <= {valid[1:0], in_valid};
        if (advance) begin
            for (i = 0; i < 32; i = i + 1)
                product[i] <= $signed(weights[8*i +: 8]) * $signed(activations[8*i +: 8]);
            for (i = 0; i < 16; i = i + 1)
                pair[i] <= {product[2*i][15], product[2*i]} + {product[2*i + 1][15], product[2*i + 1]};
            for (i = 0; i < 4; i = i + 1)
                partial[i] <= (extend(pair[i]) + extend(pair[i + 4])) +
                              (extend(pair[i + 8]) + extend(pair[i + 12]));
        end
    end

    assign partials = {partial[3], partial[2], partial[1], partial[0]};
endmodule

`default_nettype wire
