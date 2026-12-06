`timescale 1ns / 1ps
`default_nettype none

// Ready-for-OOC timing characterization top for `prefill_ws_proj` on XCK26.
// Compatible with both `ffn-fixes/physical/common/physical.tcl` and `fix3/ooc/ooc_timing.tcl`:
//   - Single top-level port: `clk`
//   - Hierarchical kernel instance name: `dut` (`keep_hierarchy = "yes"`)
//   - Configurable via Vivado `-generic MAX_BATCH=8 -generic TOK_LANES=1` (or TOK_LANES=4/8, MAX_BATCH=32)
module prefill_ws_timing #(
    parameter integer MAX_BATCH = 8,
    parameter integer TOK_LANES = 1
) (
    input wire clk
);
    wire serial_out;
    (* shreg_extract = "no", dont_touch = "yes" *) reg [31:0] prbs;
    initial prbs = 32'hf00d1234;
    always @(posedge clk)
        prbs <= {prbs[30:0], prbs[31] ^ prbs[21] ^ prbs[1] ^ prbs[0] ^ serial_out};

    wire serial_in = prbs[8];
    wire capture   = prbs[4];

    wire                     resetn, start, s_valid, s_ready, busy, done, err_cfg;
    wire [5:0]               batch_len;
    wire [31:0]              rows, row_base;
    wire [127:0]             s_data;
    wire [TOK_LANES-1:0]     m_valid;
    wire [TOK_LANES*32-1:0]  m_row_index;
    wire [TOK_LANES*6-1:0]   m_tok_index;
    wire [TOK_LANES*64-1:0]  m_value;
    wire [1:0]               flags;
    wire [31:0]              rows_done, outputs_emitted, beats_in, act_beats_in, weight_beats_in;
    wire [31:0]              busy_cycles, stall_source_cycles, stall_wbuf_bp_cycles, compute_cycles;

    localparam integer IN_BITS  = 1 + 1 + 6 + 32 + 32 + 1 + 128;
    localparam integer OUT_BITS = 1 + 1 + 1 + 1 + 2 + (9 * 32) + TOK_LANES * (1 + 32 + 6 + 64);

    scan_boundary #(
        .INPUT_BITS (IN_BITS),
        .OUTPUT_BITS(OUT_BITS)
    ) boundary (
        .clk       (clk),
        .serial_in (serial_in),
        .capture   (capture),
        .serial_out(serial_out),
        .in_bus    ({resetn, start, batch_len, rows, row_base, s_valid, s_data}),
        .out_bus   ({
            s_ready, busy, done, err_cfg, flags,
            rows_done, outputs_emitted, beats_in, act_beats_in, weight_beats_in,
            busy_cycles, stall_source_cycles, stall_wbuf_bp_cycles, compute_cycles,
            m_valid, m_row_index, m_tok_index, m_value
        })
    );

    (* keep_hierarchy = "yes" *)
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
endmodule

`default_nettype wire
