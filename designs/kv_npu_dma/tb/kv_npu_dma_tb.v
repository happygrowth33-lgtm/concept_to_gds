`timescale 1ns/1ps
module kv_npu_dma_tb;
    reg clk = 0;
    always #5 clk = !clk;
    reg reset = 1, cmd_valid = 0, cpl_ready = 0;
    reg [31:0] cmd_base;
    reg [2:0] cmd_pages;
    reg [15:0] cmd_query;
    reg [7:0] cmd_tag;
    reg [3:0] cmd_epoch;
    wire cmd_ready, mem_req_valid, mem_rsp_ready, cpl_valid, cpl_error;
    wire [31:0] mem_req_addr;
    wire [7:0] cpl_tag;
    wire [3:0] cpl_epoch;
    wire [19:0] cpl_denominator;
    wire [111:0] cpl_sums;

    reg mem_rsp_valid = 0, mem_rsp_error = 0;
    reg [31:0] mem_rsp_data;
    reg [31:0] source_words [0:27];
    integer cycles = 0, delay = 0, reads = 0, last_response = 0;
    integer mode, fault_index, stall, words;
    reg start_case = 0;
    wire mem_req_ready = !reset && delay == 0 && !mem_rsp_valid && cycles % 3 != 0;
    kv_npu_dma dut (.*);

    always @(posedge clk) begin
        cycles <= cycles + 1;
        if (reset) begin
            delay <= 0;
            mem_rsp_valid <= 0;
            reads <= 0;
            last_response <= 0;
        end else begin
            if (start_case) begin
                reads <= 0;
                last_response <= 0;
            end
            if (mem_rsp_valid && mem_rsp_ready) begin
                mem_rsp_valid <= 0;
                last_response <= cycles;
            end
            if (delay != 0) begin
                delay <= delay - 1;
                if (delay == 1)
                    mem_rsp_valid <= 1;
            end
            if (mem_req_valid && mem_req_ready) begin
                if (mode == 1 || reads >= words || (mode == 2 && reads > fault_index))
                    $fatal(1, "KDMA-2: unexpected source read %0d", reads);
                if (mem_req_addr !== cmd_base + 4 * reads)
                    $fatal(1, "KDMA-2: read %0d has unexpected address %h", reads, mem_req_addr);
                mem_rsp_data <= source_words[reads];
                mem_rsp_error <= mode == 2 && reads == fault_index;
                reads <= reads + 1;
                delay <= 1;
            end
        end
    end

    task check_completion;
        input expected_error;
        input [19:0] expected_denom;
        input [111:0] expected_sums;
        begin
            if ({cpl_valid, cmd_ready, cpl_error, cpl_tag, cpl_epoch, cpl_denominator, cpl_sums} !==
                {1'b1, 1'b0, expected_error, cmd_tag, cmd_epoch, expected_denom, expected_sums})
                $fatal(1, "KDMA-1/3: invalid completion tag=%h epoch=%h error=%b denom=%h sums=%h",
                       cpl_tag, cpl_epoch, cpl_error, cpl_denominator, cpl_sums);
        end
    endtask

    reg [4095:0] path;
    reg [19:0] expected_denom;
    reg [111:0] expected_sums;
    integer file, fields, i, started, elapsed, cases = 0, successes = 0, errors = 0, aborts = 0;
    initial begin
        if (!$value$plusargs("vectors=%s", path)) $fatal(1, "missing vectors");
        file = $fopen(path, "r");
        if (!file) $fatal(1, "cannot open vectors");
        @(negedge clk);
        reset = 0;
        fields = $fscanf(file, "%h %h %h %h %h %h %h %h %h %h", mode, cmd_base, cmd_pages,
                         cmd_query, cmd_tag, cmd_epoch, fault_index, stall, expected_denom, expected_sums);
        while (fields == 10) begin
            cases = cases + 1;
            words = mode == 1 ? 0 : 7 * cmd_pages;
            for (i = 0; i < words; i = i + 1)
                if ($fscanf(file, "%h", source_words[i]) != 1) $fatal(1, "missing source word");
            start_case = 1;
            cmd_valid = 1;
            cpl_ready = stall == 0;
            @(posedge clk);
            if (cmd_ready !== 1'b1 || cpl_valid !== 1'b0)
                $fatal(1, "KDMA-1: expected idle descriptor port");
            started = cycles;
            @(negedge clk);
            start_case = 0;
            cmd_valid = 0;
            if (mode == 3) begin
                repeat (3) begin
                    if (reads == 0) @(negedge clk);
                end
                if (reads != 1) $fatal(1, "KDMA-4: reset requires an outstanding read");
                reset = 1;
                repeat (2) begin
                    @(posedge clk);
                    if ({cmd_ready, mem_req_valid, mem_rsp_ready, cpl_valid} !== 4'b0)
                        $fatal(1, "KDMA-4: reset failed to mask the interfaces");
                end
                @(negedge clk);
                reset = 0;
                repeat (4) begin
                    @(posedge clk);
                    if ({cmd_ready, mem_req_valid, cpl_valid} !== 3'b100)
                        $fatal(1, "KDMA-4: descriptor survived reset");
                end
                @(negedge clk);
                aborts = aborts + 1;
            end else begin
                @(posedge clk);
                while (cpl_valid !== 1'b1) begin
                    if (cycles - started >= 480) $fatal(1, "KDMA-5: completion timeout");
                    @(posedge clk);
                end
                elapsed = cycles - started;
                check_completion(mode != 0, expected_denom, expected_sums);
                if (reads != (mode == 2 ? fault_index + 1 : words))
                    $fatal(1, "KDMA-2: incorrect read count %0d", reads);
                if (mode == 0) begin
                    successes = successes + 1;
                    $display("RESULT tag=%0d pages=%0d source_bytes=%0d source_last_cycle=%0d cycles=%0d denominator=%0d sums=%h",
                             cmd_tag, cmd_pages, reads * 4, last_response - started, elapsed,
                             cpl_denominator, cpl_sums);
                end else begin
                    errors = errors + 1;
                end
                if (stall > 0) begin
                    repeat (stall) begin
                        @(posedge clk);
                        check_completion(mode != 0, expected_denom, expected_sums);
                    end
                    @(negedge clk);
                    cpl_ready = 1;
                    @(posedge clk);
                end
                @(negedge clk);
                cpl_ready = 0;
            end
            fields = $fscanf(file, "%h %h %h %h %h %h %h %h %h %h", mode, cmd_base, cmd_pages,
                             cmd_query, cmd_tag, cmd_epoch, fault_index, stall, expected_denom, expected_sums);
        end
        if (fields > 0 || !$feof(file) || cases == 0) $fatal(1, "incomplete vector suite");
        $fclose(file);
        $display("PASS: %0d descriptors, %0d results, %0d errors, %0d resets", cases, successes, errors, aborts);
        $finish;
    end
endmodule
