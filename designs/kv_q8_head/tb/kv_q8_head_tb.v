`timescale 1ns/1ps
// Replays model.py vectors on kv_q8_block and kv_q8_head_tile.
module kv_q8_head_tb;
    reg clk = 0, resetn = 0;
    always #2.5 clk = ~clk;

    reg          in_valid = 0, out_ready = 1;
    reg  [255:0] weights, activations;
    wire         in_ready, out_valid;
    wire [127:0] partials;
    kv_q8_block block (.clk(clk), .resetn(resetn), .in_valid(in_valid), .in_ready(in_ready),
                       .weights(weights), .activations(activations),
                       .out_valid(out_valid), .out_ready(out_ready), .partials(partials));

    reg          start = 0, s_valid = 0;
    reg  [31:0]  rows, row_base;
    reg  [127:0] s_data;
    wire         s_ready, busy, done;
    wire [3:0]   top_valid;
    wire [127:0] top_index;
    wire [255:0] top_value;
    wire [1:0]   flags;
    wire [31:0]  rows_done, beats_in;
    wire [63:0]  checksum;
    kv_q8_head_tile tile (.clk(clk), .resetn(resetn), .start(start), .rows(rows), .row_base(row_base),
                          .s_valid(s_valid), .s_ready(s_ready), .s_data(s_data), .busy(busy), .done(done),
                          .top_valid(top_valid), .top_index(top_index), .top_value(top_value),
                          .flags(flags), .rows_done(rows_done), .beats_in(beats_in), .checksum(checksum));

    // Block results are checked in order against a queue of expectations.
    reg [127:0] expected_partials [0:1023];
    integer pushed = 0, popped = 0;
    always @(posedge clk) begin
        if (resetn && out_valid && out_ready) begin
            if (partials !== expected_partials[popped]) begin
                $display("FAIL: block %0d partials %h expected %h", popped, partials, expected_partials[popped]);
                $finish;
            end
            popped <= popped + 1;
        end
    end

    reg [1023:0] path;
    reg [7:0] kind;
    integer file, code, beats, stall, i, k, block_cases = 0, tile_cases = 0, total_beats = 0, cycles;
    reg [127:0] expected, beat;
    reg [3:0]   e_valid;
    reg [127:0] e_index;
    reg [255:0] e_value;
    reg [1:0]   e_flags;
    reg [31:0]  e_rows, lfsr = 32'h1badf00d;
    reg [63:0]  e_checksum;
    reg         done_seen, accepted;
    always @(posedge clk) if (done) done_seen <= 1;

    task step;
        begin
            @(posedge clk); #0.5;
            lfsr = {lfsr[30:0], lfsr[31] ^ lfsr[21] ^ lfsr[1] ^ lfsr[0]};
        end
    endtask

    initial begin
        if (!$value$plusargs("vectors=%s", path)) begin
            $display("FAIL: missing +vectors"); $finish;
        end
        file = $fopen(path, "r");
        repeat (4) step;
        resetn = 1;
        step;
        while ($fscanf(file, " %c", kind) == 1) begin
            if (kind == "B") begin
                code = $fscanf(file, "%h %h %h", weights, activations, expected);
                expected_partials[pushed] = expected;
                pushed = pushed + 1;
                in_valid = 1;
                // Hold the request until a clock edge samples it with in_ready
                // high. The output stall changes every cycle.
                accepted = 0;
                while (!accepted) begin
                    out_ready = lfsr[3:2] != 0;
                    #0.1 accepted = in_ready;
                    step;
                end
                in_valid = 0;
                out_ready = 1;
                if (lfsr[7]) step;
                block_cases = block_cases + 1;
            end else if (kind == "T") begin
                out_ready = 1;
                code = $fscanf(file, "%d %h %d %d", rows, row_base, beats, stall);
                start = 1; step; start = 0;
                done_seen = 0;
                for (i = 0; i < beats; i = i + 1) begin
                    code = $fscanf(file, " D %h", beat);
                    while (stall && lfsr[5:4] == 0) step;
                    s_data = beat; s_valid = 1;
                    accepted = 0;
                    while (!accepted) begin
                        #0.1 accepted = s_ready;
                        step;
                    end
                    s_valid = 0;
                    total_beats = total_beats + 1;
                end
                code = $fscanf(file, " E %h %h %h %h %h %h", e_valid, e_index, e_value, e_flags, e_rows, e_checksum);
                cycles = 0;
                while (!done_seen && cycles < 2000) begin step; cycles = cycles + 1; end
                if (!done_seen || busy) begin
                    $display("FAIL: tile case %0d did not finish", tile_cases); $finish;
                end
                if (top_valid !== e_valid || flags !== e_flags || rows_done !== e_rows ||
                    checksum !== e_checksum || beats_in !== beats) begin
                    $display("FAIL: tile case %0d valid %h/%h flags %h/%h rows %0d/%0d checksum %h/%h beats %0d/%0d",
                             tile_cases, top_valid, e_valid, flags, e_flags, rows_done, e_rows,
                             checksum, e_checksum, beats_in, beats);
                    $finish;
                end
                for (k = 0; k < 4; k = k + 1) begin
                    if (e_valid[k] && (top_index[32*k +: 32] !== e_index[32*k +: 32] ||
                                       top_value[64*k +: 64] !== e_value[64*k +: 64])) begin
                        $display("FAIL: tile case %0d entry %0d index %h/%h value %h/%h", tile_cases, k,
                                 top_index[32*k +: 32], e_index[32*k +: 32],
                                 top_value[64*k +: 64], e_value[64*k +: 64]);
                        $finish;
                    end
                end
                tile_cases = tile_cases + 1;
            end
        end
        out_ready = 1;
        repeat (8) step;
        if (popped != pushed) begin
            $display("FAIL: %0d of %0d block results seen", popped, pushed); $finish;
        end
        $display("PASS: %0d block dot products and %0d tile commands (%0d stream beats) matched the integer reference",
                 block_cases, tile_cases, total_beats);
        $finish;
    end
endmodule
