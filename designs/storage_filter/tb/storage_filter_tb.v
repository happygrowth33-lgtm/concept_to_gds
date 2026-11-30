`timescale 1ns/1ps
module storage_filter_tb;
    reg clk = 0;
    always #5 clk = !clk;
    reg reset = 0, in_valid = 0, out_ready = 0;
    reg [63:0] in_query, in_vector;
    reg [15:0] in_id;
    reg [10:0] in_threshold;
    wire in_ready, out_valid;
    wire [15:0] out_id;
    wire [10:0] out_distance;
    storage_filter dut (.*);

    integer vectors, suites, suite, fields;
    integer records, period, stall, cycle_max, p99_max;
    integer accepted, issued, received, cycle_num, latency, p99, maximum;
    integer cycle_total = 0;
    integer latencies [0:4095];
    integer timestamps [0:4095];
    reg [15:0] ids [0:4095];
    reg [10:0] distances [0:4095];
    reg match;
    reg [10:0] distance;
    reg [191:0] name;
    reg [4095:0] vector_path;

    task load_record;
        begin
            fields = $fscanf(vectors, "%h %h %d %d %d %d",
                in_query, in_vector, in_id, in_threshold, match, distance);
            if (fields != 6)
                $fatal(1, "invalid vector in suite %0s", name);
        end
    endtask

    initial begin
        if (!$value$plusargs("vectors=%s", vector_path))
            $fatal(1, "missing +vectors=<path>");
        vectors = $fopen(vector_path, "r");
        if (!vectors)
            $fatal(1, "cannot open vectors");
        fields = $fscanf(vectors, "%d", suites);
        if (fields != 1 || suites < 1)
            $fatal(1, "invalid suite count");

        for (suite = 0; suite < suites; suite = suite + 1) begin
            fields = $fscanf(vectors, "%s %d %d %d %d %d",
                name, records, period, stall, cycle_max, p99_max);
            if (fields != 6)
                $fatal(1, "invalid suite parameters");
            accepted = 0;
            issued = 0;
            received = 0;
            cycle_num = 0;
            maximum = 0;
            for (latency = 0; latency <= cycle_max; latency = latency + 1)
                latencies[latency] = 0;

            @(negedge clk);
            reset = 1;
            in_valid = 0;
            out_ready = 0;
            @(negedge clk);
            if (in_ready !== 1'b0 || out_valid !== 1'b0)
                $fatal(1, "handshake active during reset");
            reset = 0;
            load_record();
            while (accepted < records || received < issued) begin
                in_valid = accepted < records;
                out_ready = (cycle_num % period) >= stall;
                cycle_num = cycle_num + 1;
                if (cycle_num > cycle_max)
                    $fatal(1, "cycle budget exceeded in %0s", name);
                @(posedge clk);
                if (out_valid === 1'b1) begin
                    if (received >= issued)
                        $fatal(1, "%0s unsolicited output id=%0d", name, out_id);
                    if (out_id !== ids[received] || out_distance !== distances[received])
                        $fatal(1, "%0s expected id=%0d distance=%0d, got id=%0d distance=%0d",
                            name, ids[received], distances[received], out_id, out_distance);
                    if (out_ready) begin
                        latency = cycle_num - timestamps[received];
                        latencies[latency] = latencies[latency] + 1;
                        if (latency > maximum)
                            maximum = latency;
                        received = received + 1;
                    end
                end else if (out_valid !== 1'b0) begin
                    $fatal(1, "%0s unknown output valid", name);
                end
                if (in_valid && in_ready === 1'b1) begin
                    if (match) begin
                        ids[issued] = in_id;
                        distances[issued] = distance;
                        timestamps[issued] = cycle_num;
                        issued = issued + 1;
                    end
                    accepted = accepted + 1;
                    @(negedge clk);
                    if (accepted < records)
                        load_record();
                end else begin
                    @(negedge clk);
                end
            end
            in_valid = 0;
            out_ready = 1;
            repeat (4) begin
                @(posedge clk);
                if (out_valid !== 1'b0)
                    $fatal(1, "%0s duplicate output after drain", name);
                @(negedge clk);
            end

            p99 = 0;
            latency = latencies[0];
            while (latency * 100 < received * 99) begin
                p99 = p99 + 1;
                latency = latency + latencies[p99];
            end
            if (p99 > p99_max)
                $fatal(1, "%0s p99 latency %0d exceeds %0d", name, p99, p99_max);
            cycle_total = cycle_total + cycle_num;
            $display("CONTRACT_METRIC %0s %0d %0d %0d %0d %0d",
                name, accepted, received, cycle_num, p99, maximum);
        end
        $display("WORKLOAD_CYCLES=%0d", cycle_total);
        $fclose(vectors);
        $finish;
    end
endmodule
