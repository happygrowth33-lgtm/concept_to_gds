module properties (
    input clk, reset, in_valid, in_last, out_ready,
    input [31:0] in_a, in_b
);
    wire in_ready, out_valid, out_last;
    wire [127:0] out_data;
    gemm_tile dut (.*);

    reg past_valid = 0;
    reg seen_reset = 0;
    reg pending;
    reg [1:0] row;

    always @(posedge clk) begin
        past_valid <= 1;
        if (reset) begin
            seen_reset <= 1;
            pending <= 0;
            row <= 0;
            assert(!in_ready && !out_valid);
        end else if (seen_reset) begin
            assert(out_valid == pending);
            if (out_valid) begin
                assert(!in_ready);
`ifdef FRAMING
                assert(out_last == (row == 3));
`endif
            end
            if (in_valid && in_ready && in_last) begin
                assert(!pending);
                pending <= 1;
            end
            if (out_valid && out_ready) begin
                row <= row + 2'd1;
                if (out_last)
                    pending <= 0;
            end
            if (past_valid && $past(!reset && seen_reset && out_valid && !out_ready)) begin
                assert(out_valid && out_last == $past(out_last));
                assert(out_data == $past(out_data));
            end
        end
    end
endmodule
