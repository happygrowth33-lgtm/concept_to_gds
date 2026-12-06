// Illustration only. LANES must be a power of two >= 2.
module capacity_dot #(parameter LANES = 32, parameter W = 16 + $clog2(LANES)) (
    input wire clk,
    input wire [LANES*8-1:0] a, b,
    output wire signed [W-1:0] dot
);
    localparam LEVELS = $clog2(LANES);
    wire signed [W-1:0] nodes [0:LEVELS][0:LANES-1];
    for (genvar i = 0; i < LANES; i = i + 1) begin: mul_lane
        reg signed [15:0] product;
        always @(posedge clk)
            product <= $signed(a[8*i+:8]) * $signed(b[8*i+:8]);
        assign nodes[0][i] = product;
    end
    for (genvar level = 1; level <= LEVELS; level = level + 1) begin: reduce_level
        for (genvar j = 0; j < (LANES >> level); j = j + 1) begin: pair
            reg signed [W-1:0] sum;
            always @(posedge clk)
                sum <= nodes[level-1][2*j] + nodes[level-1][2*j+1];
            assign nodes[level][j] = sum;
        end
    end
    assign dot = nodes[LEVELS][0];
endmodule
