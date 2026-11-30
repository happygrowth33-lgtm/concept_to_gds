`timescale 1ns/1ps
module pulse_counter_tb;
    reg clk = 0;
    reg reset = 0;
    reg enable = 0;
    wire [7:0] count;
    integer vectors;
    integer fields;
    integer cycles = 0;
    reg next_reset;
    reg next_enable;
    reg [7:0] expected;
    reg [4095:0] vector_path;

    pulse_counter dut (.clk(clk), .reset(reset), .enable(enable), .count(count));
    always #5 clk = ~clk;

    task check_cycle;
        input next_reset;
        input next_enable;
        input [7:0] expected;
        begin
            @(negedge clk);
            reset = next_reset;
            enable = next_enable;
            @(posedge clk);
            #1;
            if (count !== expected)
                $fatal(1, "expected %0d, got %0d", expected, count);
        end
    endtask

    initial begin
        if (!$value$plusargs("vectors=%s", vector_path))
            $fatal(1, "missing +vectors=<path>");
        vectors = $fopen(vector_path, "r");
        if (!vectors)
            $fatal(1, "could not open vector file");
        fields = $fscanf(vectors, "%d %d %d", next_reset, next_enable, expected);
        while (fields == 3) begin
            check_cycle(next_reset, next_enable, expected);
            cycles = cycles + 1;
            fields = $fscanf(vectors, "%d %d %d", next_reset, next_enable, expected);
        end
        if (fields > 0 || !$feof(vectors) || cycles == 0)
            $fatal(1, "invalid vector file");
        $fclose(vectors);
        $display("PASS: matched reference model for %0d cycles", cycles);
        $finish;
    end
endmodule
