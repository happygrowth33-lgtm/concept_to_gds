module properties (
    input clk, reset, in_valid, out_ready,
    input [63:0] in_query, in_vector,
    input [15:0] in_id,
    input [10:0] in_threshold
);
    wire in_ready, out_valid;
    wire [15:0] out_id;
    wire [10:0] out_distance;
    storage_filter dut (.*);

    reg sampled = 0;
    always @(posedge clk) begin
        sampled <= 1;
        if (reset)
            assert(!in_ready && !out_valid);
        if (sampled && !reset) begin
            if ($past(reset))
                assert(!out_valid);
            if ($past(!reset && out_valid && !out_ready)) begin
                assert(out_valid);
                assert(out_id == $past(out_id));
                assert(out_distance == $past(out_distance));
            end
        end
    end
endmodule
