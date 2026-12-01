module properties (
    input clk, reset, cmd_valid, mem_req_ready, mem_rsp_valid, mem_rsp_error, cpl_ready,
    input [31:0] cmd_base, mem_rsp_data,
    input [2:0] cmd_pages,
    input [15:0] cmd_query,
    input [7:0] cmd_tag,
    input [3:0] cmd_epoch
);
    wire cmd_ready, mem_req_valid, mem_rsp_ready, cpl_valid, cpl_error;
    wire [31:0] mem_req_addr;
    wire [7:0] cpl_tag;
    wire [3:0] cpl_epoch;
    wire [19:0] cpl_denominator;
    wire [111:0] cpl_sums;
    kv_npu_dma dut (.*);

    reg sampled = 0;
    always @(posedge clk) begin
        if (!sampled)
            assume(reset);
        sampled <= 1;
        if (reset)
            assert(!(cmd_ready || mem_req_valid || mem_rsp_ready || cpl_valid));
        assert(!(mem_req_valid && mem_rsp_ready));
        assert(!(cpl_valid && (cmd_ready || mem_req_valid || mem_rsp_ready)));
        if (sampled && !reset) begin
            if ($past(reset))
                assert(cmd_ready && !(mem_req_valid || mem_rsp_ready || cpl_valid));
            if ($past(!reset && mem_req_valid && !mem_req_ready))
                assert(mem_req_valid && $stable(mem_req_addr));
            if ($past(!reset && cpl_valid && !cpl_ready))
                assert(cpl_valid && $stable({cpl_error, cpl_tag, cpl_epoch, cpl_denominator, cpl_sums}));
        end
    end
endmodule
