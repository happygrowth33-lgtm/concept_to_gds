module gemm_tile (
    input wire clk,
    input wire reset,
    input wire in_valid,
    output wire in_ready,
    input wire in_last,
    input wire [31:0] in_a,
    input wire [31:0] in_b,
    output wire out_valid,
    input wire out_ready,
    output wire [127:0] out_data,
    output wire out_last
);
    reg draining;
    reg first_beat;
    reg [1:0] row_index;
    wire [127:0] rows [0:3];

    assign in_ready = !reset && !draining;
    assign out_valid = !reset && draining;
    assign out_last = out_valid && row_index == 2'd3;
    assign out_data = rows[row_index];

    always @(posedge clk) begin
        if (reset) begin
            draining <= 1'b0;
            first_beat <= 1'b1;
            row_index <= 2'd0;
        end else if (in_valid && in_ready) begin
            first_beat <= in_last;
            if (in_last)
                draining <= 1'b1;
        end else if (out_valid && out_ready) begin
            row_index <= row_index + 2'd1;
            if (out_last)
                draining <= 1'b0;
        end
    end

    genvar row, col;
    generate
        for (row = 0; row < 4; row = row + 1) begin : row_mac
            for (col = 0; col < 4; col = col + 1) begin : col_mac
                wire signed [7:0] a = in_a[8*row +: 8];
                wire signed [7:0] b = in_b[8*col +: 8];
                wire signed [15:0] product = a * b;
                wire signed [31:0] extended_product = {{16{product[15]}}, product};
                reg signed [31:0] accum;
                wire signed [31:0] previous = first_beat ? 32'sd0 : accum;

                always @(posedge clk) begin
                    if (in_valid && in_ready)
                        begin : saturating_add
                            reg signed [32:0] sum;
                            sum = previous + extended_product;
                            accum <= sum[32] == sum[31] ? sum[31:0] :
                                     (sum[32] ? 32'h80000000 : 32'h7fffffff);
                        end
                end
                assign rows[row][32*col +: 32] = accum;
            end
        end
    endgenerate
endmodule
