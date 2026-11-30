module properties (
    input clk, reset, req_valid, page_valid, out_ready,
    input [7:0] req_tag, page_tag,
    input [3:0] req_epoch, page_epoch, page_mask,
    input [2:0] req_pages,
    input [15:0] req_query,
    input [1:0] page_index,
    input [63:0] page_keys,
    input [127:0] page_values
);
    wire req_ready, page_ready, out_valid;
    wire [7:0] out_tag;
    wire [3:0] out_epoch;
    wire [19:0] out_denominator;
    wire [111:0] out_numerators;
    kv_attention dut (.*);

    reg sampled = 0;
    always @(posedge clk) begin
        sampled <= 1;
        if (reset)
            assert(!req_ready && !page_ready && !out_valid);
        if (out_valid)
            assert(!req_ready && !page_ready);
        if (sampled && !reset) begin
            if ($past(reset))
                assert(req_ready && !out_valid && !page_ready);
            if ($past(!reset && out_valid && !out_ready)) begin
                assert(out_valid);
                assert($stable({out_tag, out_epoch, out_denominator, out_numerators}));
            end
        end
    end
endmodule
