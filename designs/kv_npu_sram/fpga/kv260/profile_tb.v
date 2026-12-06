// Simulation-only observer of the public replay. The named controller states
// are specific to the baseline and serve only to explain its latency.
`timescale 1ns/1ps
module profile_tb;
    `define TB kv_npu_kv260_tb
    `define CORE kv_npu_kv260_tb.dut.npu
    integer cycles = 0, started = 0, fetch = 0, collect = 0, send = 0, wait_result = 0;
    reg active = 0;
    always @(posedge `TB.clk) begin
        cycles = cycles + 1;
        if (`CORE.reset) begin
            if (active)
                $fatal(1, "Reset during timed workload");
        end else if (active) begin
`ifdef KV_PROFILE_BASELINE_STATES
            case (`CORE.state)
                `CORE.FETCH: fetch = fetch + 1;
                `CORE.COLLECT: collect = collect + 1;
                `CORE.SEND: send = send + 1;
                `CORE.WAIT_RESULT: wait_result = wait_result + 1;
            endcase
`endif
            if (`CORE.bus_rsp_valid && `CORE.bus_rsp_ready && !`CORE.bus_error &&
                !`CORE.bus_write && `CORE.bus_addr == 0 && `CORE.bus_rdata == 2) begin
                $display("PROFILE %0s %0d %0d %0d %0d %0d %0d", `TB.name, `TB.pages,
                         cycles - started, fetch, collect, send, wait_result);
                active = 0;
            end
        end else if (`CORE.bus_req_valid && `CORE.bus_req_ready && `CORE.bus_write &&
                     `CORE.bus_addr == 0 && `CORE.bus_wdata == 1 && !`TB.expected_error) begin
            started = cycles;
            active = 1;
            fetch = 0;
            collect = 0;
            send = 0;
            wait_result = 0;
        end
    end
    `undef TB
    `undef CORE
endmodule
