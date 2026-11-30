`timescale 1ns/1ps
// Passive observation of the published interface. Expected results are
// intentionally absent from the stimulus and checked by a separate program.
module storage_replay_tb;
    reg clk = 0;
    always #5 clk = !clk;

    reg reset, in_valid, out_ready;
    reg [63:0] in_query, in_vector;
    reg [15:0] in_id;
    reg [10:0] in_threshold;
    wire in_ready, out_valid;
    wire [15:0] out_id;
    wire [10:0] out_distance;
    storage_filter dut (.*);

    reg [4095:0] stimulus;
    integer file_id, fields, total, count, tick, index;
    integer offer [0:4095];
    reg reset_at [1:4096], ready_at [1:4096];
    reg [63:0] queries [0:4095], values [0:4095];
    reg [10:0] thresholds [0:4095];
    integer next_offer;
    reg next_reset, next_ready;
    reg [63:0] next_query, next_value;
    reg [10:0] next_threshold;

    initial begin
        reset = 1;
        in_valid = 0;
        out_ready = 0;
        in_query = 0;
        in_vector = 0;
        in_id = 0;
        in_threshold = 0;
        if (!$value$plusargs("stimulus=%s", stimulus))
            $fatal(1, "missing +stimulus=<path>");
        file_id = $fopen(stimulus, "r");
        if (!file_id)
            $fatal(1, "cannot open stimulus");
        fields = $fscanf(file_id, "%d %d", total, count);
        if (fields != 2 || total < 1 || total > 4096 || count < 1 || count > 4096)
            $fatal(1, "invalid stimulus header");
        for (tick = 1; tick <= total; tick = tick + 1) begin
            fields = $fscanf(file_id, "%b %b", next_reset, next_ready);
            if (fields != 2)
                $fatal(1, "invalid reset or ready timeline");
            reset_at[tick] = next_reset;
            ready_at[tick] = next_ready;
        end
        for (index = 0; index < count; index = index + 1) begin
            fields = $fscanf(file_id, "%d %h %h %h",
                next_offer, next_query, next_value, next_threshold);
            if (fields != 4)
                $fatal(1, "invalid record");
            offer[index] = next_offer;
            queries[index] = next_query;
            values[index] = next_value;
            thresholds[index] = next_threshold;
        end
        $fclose(file_id);

        index = 0;
        @(negedge clk);
        for (tick = 1; tick <= total; tick = tick + 1) begin
            reset = reset_at[tick];
            out_ready = ready_at[tick];
            in_valid = index < count && offer[index] <= tick && !reset;
            in_id = index[15:0];
            if (index < count) begin
                in_query = queries[index];
                in_vector = values[index];
                in_threshold = thresholds[index];
            end
            @(posedge clk);
            $display("OBS %0d %b %b %b %h %h %h %h %b %b %h %h", tick,
                reset, in_valid, in_ready, in_id, in_query, in_vector,
                in_threshold, out_ready, out_valid, out_id, out_distance);
            if (!reset && in_valid && in_ready)
                index = index + 1;
            @(negedge clk);
        end
        $finish;
    end
endmodule
