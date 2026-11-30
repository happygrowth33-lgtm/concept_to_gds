`timescale 1ns/1ps
module gemm_tile_tb;
    reg clk = 0;
    always #5 clk = !clk;

    reg reset = 0;
    reg in_valid = 0;
    reg in_last = 0;
    reg [31:0] in_a = 0;
    reg [31:0] in_b = 0;
    reg out_ready = 0;
    wire in_ready, out_valid, out_last;
    wire [127:0] out_data;
    gemm_tile dut (.*);

    integer cycles = 0;
    always @(posedge clk) cycles <= cycles + 1;

    integer vectors, fields, opcode, gap, limit, elapsed;
    integer inputs = 0, outputs = 0;
    integer benchmark_start = -1, benchmark_limit, workload_cycles = 0;
    integer workloads = 0;
    reg last;
    reg [127:0] payload;
    reg [4095:0] vector_path;

    // Each command begins on a falling edge. Wait for the next falling
    // edge after each transfer so adjacent commands can run at line rate.
    task cycle;
        begin
            @(posedge clk);
            @(negedge clk);
        end
    endtask

    task check_row;
        begin
            if (out_valid !== 1'b1 || out_data !== payload || out_last !== last)
                $fatal(1, "row %0d expected %h last=%b, got %h last=%b valid=%b",
                    outputs, payload, last, out_data, out_last, out_valid);
        end
    endtask

    initial begin
        if (!$value$plusargs("vectors=%s", vector_path))
            $fatal(1, "missing +vectors=<path>");
        vectors = $fopen(vector_path, "r");
        if (!vectors)
            $fatal(1, "could not open vector file");

        @(negedge clk);
        fields = $fscanf(vectors, "%d %h %d %d", opcode, payload, last, gap);
        while (fields == 4) begin
            case (opcode)
                0: begin
                    reset = 1;
                    cycle();
                    if (out_valid !== 1'b0 || in_ready !== 1'b0)
                        $fatal(1, "handshake active during reset");
                    reset = 0;
                    cycle();
                    if (out_valid !== 1'b0)
                        $fatal(1, "unexpected pending output after reset");
                end
                1: begin
                    repeat (gap) cycle();
                    in_a = payload[31:0];
                    in_b = payload[63:32];
                    in_last = last;
                    in_valid = 1;
                    limit = 0;
                    @(posedge clk);
                    while (in_ready !== 1'b1) begin
                        if (limit == 128)
                            $fatal(1, "input ready timeout");
                        limit = limit + 1;
                        @(posedge clk);
                    end
                    @(negedge clk);
                    in_valid = 0;
                    inputs = inputs + 1;
                end
                2: begin
                    out_ready = gap == 0;
                    limit = 0;
                    @(posedge clk);
                    while (out_valid !== 1'b1) begin
                        if (limit == 128)
                            $fatal(1, "output valid timeout");
                        limit = limit + 1;
                        @(posedge clk);
                    end
                    check_row();
                    if (gap > 0) begin
                        repeat (gap - 1) begin
                            @(posedge clk);
                            check_row();
                        end
                        @(negedge clk);
                        out_ready = 1;
                        @(posedge clk);
                        check_row();
                    end
                    @(negedge clk);
                    out_ready = 0;
                    outputs = outputs + 1;
                end
                3: begin
                    benchmark_start = cycles;
                    benchmark_limit = payload[31:0];
                end
                4: begin
                    elapsed = cycles - benchmark_start;
                    if (benchmark_start < 0 || elapsed > benchmark_limit)
                        $fatal(1, "benchmark exceeded cycle budget (%0d > %0d)", elapsed, benchmark_limit);
                    workload_cycles = workload_cycles + elapsed;
                    workloads = workloads + 1;
                    benchmark_start = -1;
                end
                default: $fatal(1, "unknown vector command %0d", opcode);
            endcase
            fields = $fscanf(vectors, "%d %h %d %d", opcode, payload, last, gap);
        end
        if (fields > 0 || !$feof(vectors) || workloads != 4 || benchmark_start != -1)
            $fatal(1, "incomplete workload vectors");
        $fclose(vectors);
        $display("PASS: %0d operand beats and %0d checked output rows", inputs, outputs);
        $display("WORKLOAD_CYCLES=%0d", workload_cycles);
        $finish;
    end
endmodule
