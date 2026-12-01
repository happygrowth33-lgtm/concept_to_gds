`timescale 1ns/1ps
module kv_npu_sram_tb;
    reg clk = 0;
    always #5 clk = !clk;
    reg reset = 1, bus_req_valid = 0, bus_write = 0, bus_rsp_ready = 0;
    reg [7:0] bus_addr;
    reg [31:0] bus_wdata;
    wire bus_req_ready, bus_rsp_valid, bus_error;
    wire [31:0] bus_rdata;
    kv_npu_sram dut (.*);

    integer cycles = 0;
    always @(posedge clk) cycles <= cycles + 1;

    reg [4095:0] path;
    reg [7:0] address;
    reg [31:0] data, observed;
    reg observed_error;
    integer vectors, fields, opcode, expect_error, hold_cycles, measured, delay_cycles;
    integer requests = 0, results = 0, benchmark_cycles = 0;
    integer request_cycle, started;

    task transfer;
        input write_enable;
        input [7:0] addr;
        input [31:0] write_data;
        input integer stall;
        integer waited;
        begin
            bus_req_valid = 1;
            bus_write = write_enable;
            bus_addr = addr;
            bus_wdata = write_data;
            bus_rsp_ready = stall == 0;
            waited = 0;
            @(posedge clk);
            while (bus_req_ready !== 1'b1) begin
                if (waited == 20) $fatal(1, "KNS-1: request timeout");
                waited = waited + 1;
                @(posedge clk);
            end
            request_cycle = cycles;
            requests = requests + 1;
            @(negedge clk);
            bus_req_valid = 0;
            waited = 0;
            @(posedge clk);
            while (bus_rsp_valid !== 1'b1) begin
                if (waited == 20) $fatal(1, "KNS-1: response timeout");
                waited = waited + 1;
                @(posedge clk);
            end
            observed = bus_rdata;
            observed_error = bus_error;
            if (stall > 0) begin
                repeat (stall) begin
                    @(negedge clk);
                    @(posedge clk);
                    if ({bus_rsp_valid, bus_error, bus_rdata} !== {1'b1, observed_error, observed})
                        $fatal(1, "KNS-1: stalled response changed");
                    if (bus_req_ready !== 1'b0)
                        $fatal(1, "KNS-1: accepted another request during stall");
                end
                @(negedge clk);
                bus_rsp_ready = 1;
                @(posedge clk);
            end
            @(negedge clk);
            bus_rsp_ready = 0;
            if (bus_rsp_valid !== 1'b0)
                $fatal(1, "KNS-1: duplicate response after transfer");
        end
    endtask

    initial begin
        if (!$value$plusargs("vectors=%s", path))
            $fatal(1, "missing vectors");
        vectors = $fopen(path, "r");
        if (!vectors)
            $fatal(1, "cannot open vectors");
        @(negedge clk);
        fields = $fscanf(vectors, "%d", opcode);
        while (fields == 1) begin
            case (opcode)
                0: begin
                    reset = 1;
                    @(posedge clk);
                    if (bus_req_ready !== 1'b0 || bus_rsp_valid !== 1'b0)
                        $fatal(1, "KNS-5: reset failed to mask handshake");
                    @(negedge clk);
                    reset = 0;
                end
                1, 2: begin
                    if ($fscanf(vectors, "%h %h %h %h", address, data, expect_error, hold_cycles) != 4)
                        $fatal(1, "malformed bus vector");
                    transfer(opcode == 1, address, data, hold_cycles);
                    if (observed_error !== expect_error[0] || observed !== (opcode == 1 ? 32'b0 : data))
                        $fatal(1, "KNS-1/2/4: addr=%h expected error=%b data=%h got error=%b data=%h",
                               address, expect_error[0], opcode == 1 ? 32'b0 : data, observed_error, observed);
                    if (opcode == 1 && address == 0 && data == 1 && expect_error == 0)
                        started = request_cycle;
                end
                3: begin
                    if ($fscanf(vectors, "%h", measured) != 1)
                        $fatal(1, "malformed poll");
                    transfer(0, 0, 0, 0);
                    while (observed !== 32'd2) begin
                        if (observed_error !== 1'b0 || observed !== 32'd1 || request_cycle - started > 160)
                            $fatal(1, "KNS-4/6: command stalled or left busy early, status=%h", observed);
                        transfer(0, 0, 0, 0);
                    end
                    if (observed_error !== 1'b0 || request_cycle - started > 160)
                        $fatal(1, "KNS-6: completion exceeded cycle limit");
                    if (measured)
                        benchmark_cycles = request_cycle - started;
                    results = results + 1;
                end
                4: begin
                    if ($fscanf(vectors, "%h", delay_cycles) != 1)
                        $fatal(1, "malformed delay");
                    repeat (delay_cycles) @(negedge clk);
                end
                default: $fatal(1, "unknown vector opcode");
            endcase
            fields = $fscanf(vectors, "%d", opcode);
        end
        if (fields > 0 || !$feof(vectors) || results != 15 || benchmark_cycles <= 0)
            $fatal(1, "incomplete vector suite");
        $display("PASS: %0d bus requests, %0d completed queries", requests, results);
        $display("WORKLOAD_CYCLES=%0d", benchmark_cycles);
        $fclose(vectors);
        $finish;
    end
endmodule
