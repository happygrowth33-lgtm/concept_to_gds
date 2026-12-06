module properties (
    input clk, reset, bus_req_valid, bus_write, bus_rsp_ready,
    input [7:0] bus_addr,
    input [31:0] bus_wdata
);
    wire bus_req_ready, bus_rsp_valid, bus_error;
    wire [31:0] bus_rdata;
    kv_npu_sram dut (.*);

    reg sampled = 0;
    always @(posedge clk) begin
        if (!sampled)
            assume(reset);
        sampled <= 1;
        if (reset)
            assert(!bus_req_ready && !bus_rsp_valid);
        if (bus_rsp_valid)
            assert(!bus_req_ready);
        if (sampled && !reset) begin
            if ($past(reset))
                assert(bus_req_ready && !bus_rsp_valid);
            if ($past(!reset && bus_rsp_valid && !bus_rsp_ready)) begin
                assert(bus_rsp_valid);
                assert($stable({bus_error, bus_rdata}));
            end
        end
    end
endmodule
