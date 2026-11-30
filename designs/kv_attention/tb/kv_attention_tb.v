`timescale 1ns/1ps
module kv_attention_tb;
    reg clk = 0;
    always #5 clk = !clk;
    reg reset = 1, req_valid = 0, page_valid = 0, out_ready = 0;
    reg [7:0] req_tag, page_tag;
    reg [3:0] req_epoch, page_epoch, page_mask;
    reg [2:0] req_pages;
    reg [15:0] req_query;
    reg [1:0] page_index;
    reg [63:0] page_keys;
    reg [127:0] page_values;
    wire req_ready, page_ready, out_valid;
    wire [7:0] out_tag;
    wire [3:0] out_epoch;
    wire [19:0] out_denominator;
    wire [111:0] out_numerators;
    kv_attention dut (.*);

    reg allow_result = 0, final_page;
    integer cycle = 0;
    always @(posedge clk) begin
        cycle <= cycle + 1;
        if (!reset && !allow_result && out_valid !== 1'b0)
            $fatal(1, "KV-5: unexpected result");
    end

    reg [7:0] expected_tag;
    reg [3:0] expected_epoch;
    reg [19:0] expected_denominator;
    reg [111:0] expected_numerators;
    reg [4095:0] path;
    integer vectors, fields, opcode, start, stall, budget, waited, elapsed;
    integer completed = 0, benchmark_cycles = 0, max_benchmark = 0;

    task check_value;
        begin
            if (out_valid !== 1'b1 ||
                {out_tag, out_epoch, out_denominator, out_numerators} !==
                {expected_tag, expected_epoch, expected_denominator, expected_numerators})
                $fatal(1, "KV-3/4/5 tag=%0d expected %h/%h, observed %h/%h",
                       expected_tag, expected_denominator, expected_numerators,
                       out_denominator, out_numerators);
            if (req_ready !== 1'b0 || page_ready !== 1'b0)
                $fatal(1, "KV-1: accepted another transaction during result");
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
            waited = 0;
            case (opcode)
                0: begin
                    reset = 1;
                    allow_result = 0;
                    @(posedge clk);
                    if (req_ready !== 1'b0 || page_ready !== 1'b0 || out_valid !== 1'b0)
                        $fatal(1, "KV-6: reset failed to mask handshake");
                    @(negedge clk);
                    reset = 0;
                end
                1: begin
                    if ($fscanf(vectors, "%h %h %h %h", req_tag, req_epoch, req_pages, req_query) != 4)
                        $fatal(1, "invalid request vector");
                    req_valid = 1;
                    @(posedge clk);
                    while (req_ready !== 1'b1) begin
                        waited = waited + 1;
                        if (waited > 140)
                            $fatal(1, "KV-1: request stalled");
                        @(posedge clk);
                    end
                    start = cycle;
                    @(negedge clk);
                    req_valid = 0;
                end
                2: begin
                    if ($fscanf(vectors, "%h %h %h %h %h %h %h",
                                page_tag, page_epoch, page_index, page_mask,
                                page_keys, page_values, final_page) != 7)
                        $fatal(1, "invalid page vector");
                    page_valid = 1;
                    @(posedge clk);
                    while (page_ready !== 1'b1) begin
                        waited = waited + 1;
                        if (waited > 140)
                            $fatal(1, "KV-3: page stalled");
                        @(posedge clk);
                    end
                    @(negedge clk);
                    page_valid = 0;
                    if (final_page)
                        allow_result = 1;
                end
                3, 4: begin
                    if ($fscanf(vectors, "%h %h %h %h %h %h", expected_tag, expected_epoch,
                                expected_denominator, expected_numerators, stall, budget) != 6)
                        $fatal(1, "invalid result vector");
                    out_ready = opcode == 3 && stall == 0;
                    @(posedge clk);
                    while (out_valid !== 1'b1) begin
                        waited = waited + 1;
                        if (waited > 140)
                            $fatal(1, "KV-5: result timeout");
                        @(posedge clk);
                    end
                    check_value();
                    if (stall > 0) begin
                        repeat (stall - 1) begin
                            @(posedge clk);
                            check_value();
                        end
                        @(negedge clk);
                        out_ready = opcode == 3;
                        @(posedge clk);
                        check_value();
                    end
                    elapsed = cycle - start;
                    if (budget > 0) begin
                        if (elapsed > budget)
                            $fatal(1, "KV-7: %0d cycles exceeds %0d", elapsed, budget);
                        $display("BENCHMARK tag=%0d cycles=%0d", expected_tag, elapsed);
                        benchmark_cycles = benchmark_cycles + elapsed;
                        if (elapsed > max_benchmark)
                            max_benchmark = elapsed;
                    end
                    @(negedge clk);
                    out_ready = 0;
                    if (opcode == 3) begin
                        completed = completed + 1;
                        allow_result = 0;
                    end
                end
                default: $fatal(1, "unknown opcode");
            endcase
            fields = $fscanf(vectors, "%d", opcode);
        end
        if (!$feof(vectors) || completed != 69)
            $fatal(1, "incomplete vector suite");
        repeat (3) @(negedge clk);
        $display("PASS: %0d completed queries; max benchmark=%0d cycles", completed, max_benchmark);
        $display("WORKLOAD_CYCLES=%0d", benchmark_cycles);
        $finish;
    end
endmodule
