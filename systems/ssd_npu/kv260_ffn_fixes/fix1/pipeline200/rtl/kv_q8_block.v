// Exact signed 8-bit dot product of 32 lanes, reduced to the four partial
// sums that the A53 fallback (smull + saddlp) produces. Lane i contributes to
// partial (i % 8) / 2. Three register stages, one block per cycle.
module kv_q8_block (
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
    reg signed [16:0] pair [0:15];
    reg signed [31:0] partial [0:3];
    integer i;

    function signed [31:0] extend;
        input signed [16:0] value;
        extend = {{15{value[16]}}, value};
    endfunction

    always @(posedge clk) begin
        if (!resetn)
            valid <= 3'b000;
        else if (advance)
            valid <= {valid[1:0], in_valid};
        if (advance) begin
            for (i = 0; i < 32; i = i + 1)
                product[i] <= $signed(weights[8*i +: 8]) * $signed(activations[8*i +: 8]);
            // Products 2k and 2k+1 always share a partial.
            for (i = 0; i < 16; i = i + 1)
                pair[i] <= {product[2*i][15], product[2*i]} + {product[2*i + 1][15], product[2*i + 1]};
            // pair[p] holds lanes 2p and 2p+1, so it belongs to partial p % 4.
            for (i = 0; i < 4; i = i + 1)
                partial[i] <= (extend(pair[i]) + extend(pair[i + 4])) +
                              (extend(pair[i + 8]) + extend(pair[i + 12]));
        end
    end

    assign partials = {partial[3], partial[2], partial[1], partial[0]};
endmodule
