// Synthesizable 128-bit AXI4 read-only burst engine for Zynq UltraScale+ S_AXI_HPx_FPD.
// Matches build/kv260-max-campaign/INTERFACE.md (Reader v1) pin-for-pin.
`default_nettype none

module kv_hp_reader #(
    parameter integer MAX_BURST_BEATS = 16,   // 1..256 beats (16 beats = 256 B recommended)
    parameter integer MAX_OUTSTANDING = 8,    // Power of two >= 2; pipelined AR bursts in flight
    parameter integer FIFO_DEPTH      = 128,  // Power of two >= MAX_BURST_BEATS * MAX_OUTSTANDING
    parameter integer ENABLE_CANCEL   = 0
) (
    input  wire         clk,
    input  wire         resetn,

    input wire cancel, output wire protocol_error,
    input  wire         start,
    input  wire [31:0]  base_addr,
    input  wire [31:0]  length_bytes,
    output wire         busy,
    output reg          done,
    output reg          fault,

    output wire         stream_valid,
    output wire [127:0] stream_data,
    input  wire         stream_ready,

    output wire [31:0]  m_axi_araddr,
    output wire [7:0]   m_axi_arlen,
    output wire [2:0]   m_axi_arsize,
    output wire [1:0]   m_axi_arburst,
    output wire         m_axi_arvalid,
    input  wire         m_axi_arready,
    input  wire [127:0] m_axi_rdata,
    input  wire [1:0]   m_axi_rresp,
    input  wire         m_axi_rlast,
    input  wire         m_axi_rvalid,
    output wire         m_axi_rready
);
    localparam [1:0] S_IDLE   = 2'd0,
                     S_RUN    = 2'd1,
                     S_REJECT = 2'd2;
    localparam [1:0] AXI_OKAY = 2'b00;

    localparam integer FIFO_AW = $clog2(FIFO_DEPTH);
    localparam integer OSTD_AW = $clog2(MAX_OUTSTANDING);
    localparam [31:0]  MAX_BURST_U32  = MAX_BURST_BEATS;
    localparam [31:0]  MAX_OSTD_U32   = MAX_OUTSTANDING;
    localparam [31:0]  FIFO_DEPTH_U32 = FIFO_DEPTH;

    reg [1:0] state;
    assign busy = (state != S_IDLE);

    // Address/length validation at start:
    // - 16B aligned base and length
    // - Nonzero length
    // - Entire span [base_addr, base_addr + length_bytes) within 2 GiB DDR_LOW (<= 0x8000_0000) without 32b wrap
    wire [32:0] span_end = {1'b0, base_addr} + {1'b0, length_bytes};
    wire start_valid = (base_addr[3:0] == 4'b0000) &&
                       (length_bytes != 32'd0) &&
                       (length_bytes[3:0] == 4'b0000) &&
                       (span_end <= 33'h0_8000_0000);

    // AR generator state
    reg [31:0] cur_addr;
    reg [28:0] rem_beats;
    reg        ar_valid_q;
    reg [31:0] ar_addr_q;
    reg [7:0]  ar_len_q;

    assign m_axi_araddr  = ar_addr_q;
    assign m_axi_arlen   = ar_len_q;
    assign m_axi_arsize  = 3'b100; // 16 bytes per beat (128-bit)
    assign m_axi_arburst = 2'b01;  // INCR
    assign m_axi_arvalid = resetn && ar_valid_q;
    assign m_axi_rready  = resetn && (state == S_RUN);

    // 4 KiB page boundary calculation: beats remaining in current 4 KiB page = 256 - cur_addr[11:4]
    wire [8:0] beats_to_4k = 9'd256 - {1'b0, cur_addr[11:4]};
    wire [8:0] max_b       = MAX_BURST_U32[8:0];
    wire [8:0] page_capped = (beats_to_4k < max_b) ? beats_to_4k : max_b;
    wire [8:0] issue_beats = (rem_beats < {20'd0, page_capped}) ? rem_beats[8:0] : page_capped;
    wire [7:0] issue_arlen = issue_beats[7:0] - 8'd1;

    // Outstanding burst-length FIFO (tracks expected arlen per issued burst)
    reg [7:0]         len_fifo [0:MAX_OUTSTANDING-1];
    reg [OSTD_AW-1:0] len_wr_ptr;
    reg [OSTD_AW-1:0] len_rd_ptr;
    reg [OSTD_AW:0]   ar_inflight;

    // Synchronous Simple Dual-Port data FIFO + registered output stage (1 beat/clk, 0 bubbles)
    reg [127:0]       data_fifo [0:FIFO_DEPTH-1];
    reg [FIFO_AW-1:0] fifo_wr_ptr;
    reg [FIFO_AW-1:0] fifo_rd_ptr;
    reg [FIFO_AW:0]   fifo_count;
    reg [FIFO_AW:0]   pipe_beats; // Beats reserved on AR not yet moved out of data_fifo

    reg               out_valid_q;
    reg [127:0]       out_data_q;

    assign stream_valid = out_valid_q;
    assign stream_data  = out_data_q;

    // R channel tracking & fault detection
    reg       err_latched;
    reg [8:0] r_beat_idx;

    wire r_fire = (state == S_RUN) && m_axi_rvalid && m_axi_rready;
    wire [7:0] expected_arlen = len_fifo[len_rd_ptr];
    wire r_has_burst = (ar_inflight != 0);
    wire r_len_ok = m_axi_rlast ? (r_beat_idx == {1'b0, expected_arlen})
                                : (r_beat_idx <  {1'b0, expected_arlen});
    wire r_ok = !err_latched && r_has_burst && (m_axi_rresp == AXI_OKAY) && r_len_ok;
    wire r_err_now = r_fire && !r_ok;
    assign protocol_error = state==S_RUN && (err_latched || r_err_now);
    wire cancelled=ENABLE_CANCEL!=0 && cancel;
    wire err_any   = err_latched || r_err_now || cancelled;

    wire r_push       = r_fire && r_ok;
    wire r_burst_done = r_fire && r_has_burst && m_axi_rlast;

    // Downstream pop & internal FIFO-to-output transfer
    wire out_pop    = out_valid_q && stream_ready;
    wire mem_to_out = (state == S_RUN) && !err_any && (fifo_count != 0) && (!out_valid_q || stream_ready);

    // Reservation and outstanding checks for loading the next AR burst
    wire [FIFO_AW:0] pipe_after_pop = pipe_beats - (mem_to_out ? {{FIFO_AW{1'b0}}, 1'b1} : {(FIFO_AW+1){1'b0}});
    wire [OSTD_AW:0] ostd_after_r   = ar_inflight - (r_burst_done ? {{OSTD_AW{1'b0}}, 1'b1} : {(OSTD_AW+1){1'b0}});
    wire [31:0]      pipe_after_u32 = {{(31-FIFO_AW){1'b0}}, pipe_after_pop};
    wire [31:0]      issue_u32      = {23'd0, issue_beats};
    wire [31:0]      ostd_after_u32 = {{(31-OSTD_AW){1'b0}}, ostd_after_r};

    wire ar_slot_free = !ar_valid_q || m_axi_arready;
    wire can_load_ar  = (state == S_RUN) &&
                        !err_any &&
                        (rem_beats != 29'd0) &&
                        ar_slot_free &&
                        (ostd_after_u32 < MAX_OSTD_U32) &&
                        ((pipe_after_u32 + issue_u32) <= FIFO_DEPTH_U32);

    wire [31:0] pipe_next_u32 = pipe_after_u32 + (can_load_ar ? issue_u32 : 32'd0);

    wire ar_valid_next = can_load_ar ? 1'b1 : (ar_valid_q && !m_axi_arready);
    wire [OSTD_AW:0] ostd_next = ostd_after_r + (can_load_ar ? {{OSTD_AW{1'b0}}, 1'b1} : {(OSTD_AW+1){1'b0}});
    wire [FIFO_AW:0] fifo_count_next = fifo_count
                                     + (r_push ? {{FIFO_AW{1'b0}}, 1'b1} : {(FIFO_AW+1){1'b0}})
                                     - (mem_to_out ? {{FIFO_AW{1'b0}}, 1'b1} : {(FIFO_AW+1){1'b0}});
    wire out_valid_next = mem_to_out ? 1'b1 : (out_pop ? 1'b0 : out_valid_q);

    wire normal_finish = (state == S_RUN) && !err_any &&
                         (rem_beats == 29'd0) && !can_load_ar &&
                         !ar_valid_next && (ostd_next == 0) &&
                         (fifo_count_next == 0) && !out_valid_next;

    wire fault_finish  = (state == S_RUN) && err_any &&
                         !ar_valid_next && (ostd_next == 0);

    always @(posedge clk) begin
        if (!resetn) begin
            state       <= S_IDLE;
            done        <= 1'b0;
            fault       <= 1'b0;
            cur_addr    <= 32'd0;
            rem_beats   <= 29'd0;
            ar_valid_q  <= 1'b0;
            ar_addr_q   <= 32'd0;
            ar_len_q    <= 8'd0;
            len_wr_ptr  <= {OSTD_AW{1'b0}};
            len_rd_ptr  <= {OSTD_AW{1'b0}};
            ar_inflight <= {(OSTD_AW+1){1'b0}};
            fifo_wr_ptr <= {FIFO_AW{1'b0}};
            fifo_rd_ptr <= {FIFO_AW{1'b0}};
            fifo_count  <= {(FIFO_AW+1){1'b0}};
            pipe_beats  <= {(FIFO_AW+1){1'b0}};
            out_valid_q <= 1'b0;
            out_data_q  <= 128'd0;
            err_latched <= 1'b0;
            r_beat_idx  <= 9'd0;
        end else begin
            done <= 1'b0;

            case (state)
                S_IDLE: begin
                    out_valid_q <= 1'b0;
                    ar_valid_q  <= 1'b0;
                    if (start) begin
                        if (start_valid) begin
                            state       <= S_RUN;
                            fault       <= 1'b0;
                            cur_addr    <= base_addr;
                            rem_beats   <= {1'b0, length_bytes[31:4]};
                            len_wr_ptr  <= {OSTD_AW{1'b0}};
                            len_rd_ptr  <= {OSTD_AW{1'b0}};
                            ar_inflight <= {(OSTD_AW+1){1'b0}};
                            fifo_wr_ptr <= {FIFO_AW{1'b0}};
                            fifo_rd_ptr <= {FIFO_AW{1'b0}};
                            fifo_count  <= {(FIFO_AW+1){1'b0}};
                            pipe_beats  <= {(FIFO_AW+1){1'b0}};
                            err_latched <= 1'b0;
                            r_beat_idx  <= 9'd0;
                        end else begin
                            state <= S_REJECT;
                            fault <= 1'b0;
                        end
                    end
                end

                S_REJECT: begin
                    state <= S_IDLE;
                    done  <= 1'b1;
                    fault <= 1'b1;
                end

                S_RUN: begin
                    if (r_err_now || cancelled)
                        err_latched <= 1'b1;

                    // AR channel update
                    if (can_load_ar) begin
                        ar_valid_q           <= 1'b1;
                        ar_addr_q            <= cur_addr;
                        ar_len_q             <= issue_arlen;
                        cur_addr             <= cur_addr + ({23'd0, issue_beats} << 4);
                        rem_beats            <= rem_beats - {20'd0, issue_beats};
                        len_fifo[len_wr_ptr] <= issue_arlen;
                        len_wr_ptr           <= len_wr_ptr + {{(OSTD_AW-1){1'b0}}, 1'b1};
                    end else if (ar_valid_q && m_axi_arready) begin
                        ar_valid_q <= 1'b0;
                    end

                    if (r_burst_done)
                        len_rd_ptr <= len_rd_ptr + {{(OSTD_AW-1){1'b0}}, 1'b1};

                    ar_inflight <= ostd_next;
                    pipe_beats  <= pipe_next_u32[FIFO_AW:0];

                    // R beat index within active burst
                    if (r_fire) begin
                        if (m_axi_rlast)
                            r_beat_idx <= 9'd0;
                        else if (r_beat_idx != 9'h1ff)
                            r_beat_idx <= r_beat_idx + 9'd1;
                    end

                    // Data FIFO write & read
                    if (r_push) begin
                        data_fifo[fifo_wr_ptr] <= m_axi_rdata;
                        fifo_wr_ptr            <= fifo_wr_ptr + {{(FIFO_AW-1){1'b0}}, 1'b1};
                    end

                    if (mem_to_out) begin
                        out_data_q  <= data_fifo[fifo_rd_ptr];
                        fifo_rd_ptr <= fifo_rd_ptr + {{(FIFO_AW-1){1'b0}}, 1'b1};
                        out_valid_q <= 1'b1;
                    end else if (out_pop) begin
                        out_valid_q <= 1'b0;
                    end

                    fifo_count <= fifo_count_next;

                    // Terminal completion check
                    if (normal_finish) begin
                        state       <= S_IDLE;
                        done        <= 1'b1;
                        fault       <= 1'b0;
                        out_valid_q <= 1'b0;
                    end else if (fault_finish) begin
                        state       <= S_IDLE;
                        done        <= 1'b1;
                        fault       <= 1'b1;
                        out_valid_q <= 1'b0;
                        fifo_count  <= {(FIFO_AW+1){1'b0}};
                        pipe_beats  <= {(FIFO_AW+1){1'b0}};
                    end
                end

                default: state <= S_IDLE;
            endcase
        end
    end
endmodule

`default_nettype wire
