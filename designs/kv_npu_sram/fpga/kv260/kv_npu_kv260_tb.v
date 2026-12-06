`timescale 1ns/1ps
module kv_npu_kv260_tb;
    reg clk = 0, reset = 0;
    reg [10:0] control = 11'h400;
    reg [31:0] write_data = 0;
    wire [31:0] read_data;
    wire [1:0] status;
    always #5 clk = !clk;
    kv_npu_kv260 dut (clk, reset, control, write_data, read_data, status);

    reg toggle = 0;
    reg [31:0] actual;
    reg error;
    integer polls;
    integer transactions = 0, cases = 0;

    task transfer;
        input wr;
        input [7:0] addr;
        input [31:0] data;
        integer wait_cycles;
        begin
            @(negedge clk);
            write_data = data;
            control = {1'b0, toggle, wr, addr};
            repeat (2) @(negedge clk);
            toggle = !toggle;
            control[9] = toggle;
            for (wait_cycles = 0; wait_cycles < 16 && status[0] !== toggle;
                 wait_cycles = wait_cycles + 1)
                @(negedge clk);
            if (status[0] !== toggle)
                $fatal(1, "bridge acknowledgment timeout at %h", addr);
            actual = read_data;
            error = status[1];
            transactions = transactions + 1;
        end
    endtask

    integer fd, code, n, pages;
    reg [7:0] address;
    reg [31:0] value, stall;
    reg expected_error;
    reg [8*160-1:0] line;
    reg [8*4096-1:0] path;
    reg [8*64-1:0] name;

    initial begin
        if (!$value$plusargs("vectors=%s", path))
            $fatal(1, "missing +vectors");
        fd = $fopen(path, "r");
        if (fd == 0)
            $fatal(1, "could not read vectors");
        while ($fgets(line, fd) != 0) begin
            n = $sscanf(line, "%d", code);
            if (n != 1) $fatal(1, "malformed vector: %s", line);
            case (code)
                0: begin
                    @(negedge clk);
                    toggle = !toggle;
                    control = {1'b1, toggle, 9'b0};
                    repeat (2) @(negedge clk);
                    if (status !== {1'b0, toggle} || read_data !== 0)
                        $fatal(1, "reset did not clear response and synchronize toggle");
                    control[10] = 0;
                end
                1, 2: begin
                    n = $sscanf(line, "%d %h %h %h %h", code, address, value, expected_error, stall);
                    if (n != 5) $fatal(1, "malformed transfer: %s", line);
                    transfer(code == 1, address, code == 1 ? value : 32'b0);
                    if (error !== expected_error || actual !== (code == 1 ? 32'b0 : value))
                        $fatal(1, "%s transaction %0d at %h returned %h error=%b, expected %h error=%b",
                               name, transactions, address, actual, error,
                               code == 1 ? 32'b0 : value, expected_error);
                end
                3: begin
                    transfer(0, 8'h00, 0);
                    for (polls = 1; polls < 160 && actual === 1; polls = polls + 1)
                        transfer(0, 8'h00, 0);
                    if (error !== 0 || actual !== 2)
                        $fatal(1, "%s failed completion with status %h", name, actual);
                end
                4: begin
                    n = $sscanf(line, "%d %s %d", code, name, pages);
                    if (n != 3) $fatal(1, "malformed case: %s", line);
                    cases = cases + 1;
                end
                default: $fatal(1, "unknown vector: %s", line);
            endcase
        end
        if (cases == 0) $fatal(1, "empty suite");
        $display("PASS: KV260 RTL bridge matched %0d queries across %0d transfers", cases, transactions);
        $finish;
    end
endmodule
