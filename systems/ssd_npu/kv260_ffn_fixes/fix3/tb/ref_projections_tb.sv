`timescale 1ns / 1ps

// Cycle-accurate scalar reference testbench wrapping unaltered `projections.v` (B=1).
// Runs one token vector against `rows` Q8_0 weight rows under identical stall modes,
// counting busy_cycles, beats_in, stall_source_cycles, first/last output cycle, and Q24.40 values.
module ref_projections_tb;
    localparam integer MAX_MEM_BEATS = 200000;

    reg         clk = 1'b0;
    always #4.0 clk = ~clk;  // 125 MHz (8.0 ns) nominal simulation clock

    reg         resetn   = 1'b0;
    reg         start    = 1'b0;
    reg  [31:0] rows     = 32'd0;
    reg  [31:0] row_base = 32'd0;
    wire        s_valid;
    wire        s_ready;
    wire [127:0] s_data;
    wire        busy, done, m_valid;
    wire [31:0] m_index, rows_done, beats_in;
    wire signed [63:0] m_value;
    wire [1:0]  flags;

    ref_projections dut (
        .clk      (clk),
        .resetn   (resetn),
        .start    (start),
        .rows     (rows),
        .row_base (row_base),
        .s_valid  (s_valid),
        .s_ready  (s_ready),
        .s_data   (s_data),
        .busy     (busy),
        .done     (done),
        .m_valid  (m_valid),
        .m_index  (m_index),
        .m_value  (m_value),
        .flags    (flags),
        .rows_done(rows_done),
        .beats_in (beats_in)
    );

    reg [127:0] mem [0:MAX_MEM_BEATS-1];
    integer total_beats = 0;
    integer stall_mode  = 0;
    integer stall_seed  = 0;
    integer beat_ptr    = 0;
    integer cyc         = 0;
    integer busy_cycles = 0;
    integer stall_src   = 0;
    integer first_cyc   = -1;
    integer last_cyc    = -1;
    integer out_count   = 0;
    integer out_fd      = 0;

    reg [31:0] lfsr = 32'hC0DE_2027;
    wire stall_allow =
        (stall_mode == 0) ? 1'b1 :
        (stall_mode == 1) ? (lfsr[1:0] == 2'b00) :
                            (lfsr[1:0] != 2'b11);

    assign s_valid = busy && (beat_ptr < total_beats) && stall_allow;
    assign s_data  = (beat_ptr < total_beats) ? mem[beat_ptr] : 128'd0;

    always @(posedge clk) begin
        if (!resetn) begin
            lfsr     <= 32'hC0DE_2027 ^ stall_seed[31:0];
            beat_ptr <= 0;
        end else begin
            if (busy) begin
                lfsr        <= {lfsr[30:0], lfsr[31] ^ lfsr[21] ^ lfsr[1] ^ lfsr[0]};
                cyc         <= cyc + 1;
                busy_cycles <= busy_cycles + 1;
                if (s_ready && !s_valid && (beat_ptr < total_beats))
                    stall_src <= stall_src + 1;
                if (s_valid && s_ready)
                    beat_ptr <= beat_ptr + 1;
            end
            if (m_valid) begin
                if (first_cyc < 0)
                    first_cyc <= cyc;
                last_cyc  <= cyc;
                out_count <= out_count + 1;
                if (out_fd != 0)
                    $fdisplay(out_fd, "%0d,%0d,%0d", m_index, m_value, cyc);
            end
        end
    end

    reg [2047:0] in_path;
    reg [2047:0] out_path;
    integer guard;
    integer dummy;

    initial begin
        in_path  = 0;
        out_path = 0;
        dummy = $value$plusargs("IN=%s", in_path);
        dummy = $value$plusargs("OUT=%s", out_path);
        dummy = $value$plusargs("ROWS=%d", rows);
        dummy = $value$plusargs("BASE=%d", row_base);
        dummy = $value$plusargs("BEATS=%d", total_beats);
        dummy = $value$plusargs("STALL=%d", stall_mode);
        dummy = $value$plusargs("SEED=%d", stall_seed);

        if (total_beats > 0)
            $readmemh(in_path, mem, 0, total_beats - 1);
        if (out_path != 0)
            out_fd = $fopen(out_path, "w");

        repeat (4) @(negedge clk);
        resetn = 1'b1;
        repeat (2) @(negedge clk);

        start = 1'b1;
        @(negedge clk);
        start = 1'b0;

        guard = 0;
        while (!done && guard < 20000000) begin
            @(posedge clk);
            guard = guard + 1;
        end
        if (!done) begin
            $display("FAIL_TIMEOUT");
            $finish(1);
        end
        @(posedge clk);
        if (out_fd != 0)
            $fclose(out_fd);

        $display(
            "PASS busy_cycles=%0d beats_in=%0d rows_done=%0d outputs_emitted=%0d stall_source_cycles=%0d flags=%0d first_out_cycle=%0d last_out_cycle=%0d",
            busy_cycles, beats_in, rows_done, out_count, stall_src, flags, first_cyc, last_cyc
        );
        $finish(0);
    end
endmodule
