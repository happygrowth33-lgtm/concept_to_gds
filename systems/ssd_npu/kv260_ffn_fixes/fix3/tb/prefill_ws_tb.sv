`timescale 1ns / 1ps

// Self-checking / trace-emitting SystemVerilog testbench for `prefill_ws_proj`.
// Compatible with both Icarus Verilog (`iverilog -g2012`) and Verilator (`--binary`).
module prefill_ws_tb #(
    parameter integer MAX_BATCH = 8,
    parameter integer TOK_LANES = 1
);
    localparam integer MAX_MEM_BEATS = 200000;

    reg clk = 1'b0;
    always #4.0 clk = ~clk;

    reg         resetn    = 1'b0;
    reg         start     = 1'b0;
    reg  [5:0]  batch_len = 6'd1;
    reg  [31:0] rows      = 32'd0;
    reg  [31:0] row_base  = 32'd0;

    wire                     s_valid;
    wire                     s_ready;
    wire [127:0]             s_data;
    wire                     busy, done, err_cfg;
    wire [TOK_LANES-1:0]     m_valid;
    wire [TOK_LANES*32-1:0]  m_row_index;
    wire [TOK_LANES*6-1:0]   m_tok_index;
    wire [TOK_LANES*64-1:0]  m_value;
    wire [1:0]               flags;
    wire [31:0]              rows_done, outputs_emitted, beats_in, act_beats_in, weight_beats_in;
    wire [31:0]              busy_cycles, stall_source_cycles, stall_wbuf_bp_cycles, compute_cycles;

    prefill_ws_proj #(
        .MAX_BATCH(MAX_BATCH),
        .TOK_LANES(TOK_LANES)
    ) dut (
        .clk                           (clk),
        .resetn                        (resetn),
        .start                         (start),
        .batch_len                     (batch_len),
        .rows                          (rows),
        .row_base                      (row_base),
        .s_valid                       (s_valid),
        .s_ready                       (s_ready),
        .s_data                        (s_data),
        .busy                          (busy),
        .done                          (done),
        .err_cfg                       (err_cfg),
        .m_valid                       (m_valid),
        .m_row_index                   (m_row_index),
        .m_tok_index                   (m_tok_index),
        .m_value                       (m_value),
        .flags                         (flags),
        .rows_done                     (rows_done),
        .outputs_emitted               (outputs_emitted),
        .beats_in                      (beats_in),
        .act_beats_in                  (act_beats_in),
        .weight_beats_in               (weight_beats_in),
        .busy_cycles                   (busy_cycles),
        .stall_source_cycles           (stall_source_cycles),
        .stall_wbuf_backpressure_cycles(stall_wbuf_bp_cycles),
        .compute_active_cycles         (compute_cycles)
    );

    reg [127:0] mem [0:MAX_MEM_BEATS-1];
    integer total_beats = 0;
    integer stall_mode  = 0;
    integer stall_seed  = 0;
    integer reset_test  = 0;
    integer beat_ptr    = 0;
    integer cyc         = 0;
    integer first_cyc   = -1;
    integer last_cyc    = -1;
    integer out_fd      = 0;

    reg [31:0] lfsr = 32'hC0DE_2027;
    wire stall_allow =
        (stall_mode == 0) ? 1'b1 :
        (stall_mode == 1) ? (lfsr[1:0] == 2'b00) :
                            (lfsr[1:0] != 2'b11);

    assign s_valid = busy && (beat_ptr < total_beats) && stall_allow;
    assign s_data  = (beat_ptr < total_beats) ? mem[beat_ptr] : 128'd0;

    integer ln;
    reg [31:0]        r_idx;
    reg [5:0]         t_idx;
    reg signed [63:0] q_val;

    always @(posedge clk) begin
        if (!resetn) begin
            lfsr     <= 32'hC0DE_2027 ^ stall_seed[31:0];
            beat_ptr <= 0;
            cyc      <= 0;
        end else begin
            if (busy) begin
                lfsr <= {lfsr[30:0], lfsr[31] ^ lfsr[21] ^ lfsr[1] ^ lfsr[0]};
                cyc  <= cyc + 1;
                if (s_valid && s_ready)
                    beat_ptr <= beat_ptr + 1;
            end
            for (ln = 0; ln < TOK_LANES; ln = ln + 1) begin
                if (m_valid[ln]) begin
                    if (first_cyc < 0)
                        first_cyc <= cyc;
                    last_cyc <= cyc;
                    r_idx = m_row_index[ln*32 +: 32];
                    t_idx = m_tok_index[ln*6  +: 6];
                    q_val = m_value[ln*64     +: 64];
                    if (out_fd != 0)
                        $fdisplay(out_fd, "%0d,%0d,%0d,%0d", r_idx, t_idx, q_val, cyc);
                end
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
        dummy = $value$plusargs("BATCH=%d", batch_len);
        dummy = $value$plusargs("ROWS=%d", rows);
        dummy = $value$plusargs("BASE=%d", row_base);
        dummy = $value$plusargs("BEATS=%d", total_beats);
        dummy = $value$plusargs("STALL=%d", stall_mode);
        dummy = $value$plusargs("SEED=%d", stall_seed);
        dummy = $value$plusargs("RESET_TEST=%d", reset_test);

        if (total_beats > 0)
            $readmemh(in_path, mem, 0, total_beats - 1);
        if (out_path != 0)
            out_fd = $fopen(out_path, "w");

        repeat (4) @(negedge clk);
        resetn = 1'b1;
        repeat (2) @(negedge clk);

        if (reset_test != 0) begin
            // Launch, run 60 cycles mid-transfer, assert synchronous reset, then rerun cleanly
            start = 1'b1;
            @(negedge clk);
            start = 1'b0;
            repeat (60) @(negedge clk);
            resetn = 1'b0;
            repeat (2) @(negedge clk);
            if (busy || (m_valid != {TOK_LANES{1'b0}})) begin
                $display("FAIL_RESET_RECOVERY");
                $finish(1);
            end
            first_cyc = -1;
            last_cyc  = -1;
            resetn = 1'b1;
            repeat (2) @(negedge clk);
        end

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
            "PASS busy_cycles=%0d beats_in=%0d act_beats_in=%0d weight_beats_in=%0d rows_done=%0d outputs_emitted=%0d stall_source_cycles=%0d stall_wbuf_bp_cycles=%0d compute_active_cycles=%0d flags=%0d err_cfg=%0d first_out_cycle=%0d last_out_cycle=%0d",
            busy_cycles, beats_in, act_beats_in, weight_beats_in, rows_done, outputs_emitted,
            stall_source_cycles, stall_wbuf_bp_cycles, compute_cycles, flags, err_cfg, first_cyc, last_cyc
        );
        $finish(0);
    end
endmodule
