`timescale 1ns / 1ps
`default_nettype none

// FFN-FIX3-20261207: Area-Bounded Weight-Stationary Prefill Q8_0 Projection Engine.
//
// Loads the native Q8_0 activation batch once and streams width-matched
// weight rows through a two-row ping-pong weight tile. Each token lane
// uses the existing exact signed Q40 accumulation and error policy.
module prefill_ws_proj #(
    parameter integer MAX_BATCH = 8,
    parameter integer TOK_LANES = 1,
    parameter integer MAX_BLOCKS = 64
) (
    input  wire                     clk,
    input  wire                     resetn,
    input  wire                     start,
    input  wire [5:0]               batch_len,
    input  wire [31:0]              rows,
    input  wire [31:0]              row_base,

    input  wire [6:0]                blocks,
    input  wire [7:0]                activation_row_beats,
    input  wire [19:0]               total_weight_beats,

    // Single 128-bit (16 B/beat) input stream (same port budget as projections.v)
    input  wire                     s_valid,
    output wire                     s_ready,
    input  wire [127:0]             s_data,

    output reg                      busy,
    output reg                      done,
    output reg                      err_cfg,

    // Per-lane Q24.40 outputs (sink always ready per PROJ-04)
    output wire [TOK_LANES-1:0]     m_valid,
    output wire [TOK_LANES*32-1:0]  m_row_index,
    output wire [TOK_LANES*6-1:0]   m_tok_index,
    output wire [TOK_LANES*64-1:0]  m_value,
    output wire [1:0]               flags,

    // Hardware-measured cycle, beat, output, and stall counters
    output reg  [31:0]              rows_done,
    output reg  [31:0]              outputs_emitted,
    output reg  [31:0]              beats_in,
    output reg  [31:0]              act_beats_in,
    output reg  [31:0]              weight_beats_in,
    output reg  [31:0]              busy_cycles,
    output reg  [31:0]              stall_source_cycles,
    output reg  [31:0]              stall_wbuf_backpressure_cycles,
    output reg  [31:0]              compute_active_cycles
);

    function automatic integer clog2_min1;
        input integer value;
        integer v;
        begin
            v = value - 1;
            clog2_min1 = 0;
            while (v > 0) begin
                v = v >> 1;
                clog2_min1 = clog2_min1 + 1;
            end
            if (clog2_min1 < 1)
                clog2_min1 = 1;
        end
    endfunction

    localparam integer MAX_GROUPS = (MAX_BATCH + TOK_LANES - 1) / TOK_LANES;
    localparam integer GRP_W      = clog2_min1(MAX_GROUPS);
    localparam integer BLOCK_ADDR_W = clog2_min1(MAX_BLOCKS);
    localparam integer ACT_ADDR_W = (MAX_GROUPS <= 1) ? BLOCK_ADDR_W : (BLOCK_ADDR_W + GRP_W);
    localparam [6:0] MAX_BLOCK_COUNT = MAX_BLOCKS[6:0];

    localparam [1:0] IDLE    = 2'd0;
    localparam [1:0] ACT     = 2'd1;
    localparam [1:0] WEIGHTS = 2'd2;
    localparam [1:0] DRAIN   = 2'd3;

    reg [1:0]  state;
    reg [5:0]  batch_len_r;
    reg [31:0] rows_r;
    reg [31:0] base_r;
    reg [19:0] expected_w_beats;
    reg [7:0]  expected_act_row_beats;
    reg [BLOCK_ADDR_W-1:0] last_block;
    wire [6:0] last_requested_block = blocks - 7'd1;

    // 16B -> 34B gearbox (shared sequentially between ACT load and WEIGHTS unpack)
    reg [511:0] bytes;
    reg [6:0]   count;
    reg [7:0]   act_tok_beats;
    reg [5:0]   act_tok_idx;
    reg [5:0]   act_wr_lane;
    reg [GRP_W-1:0] act_wr_grp;
    reg [BLOCK_ADDR_W-1:0] act_blk_idx;

    // Two-row ping-pong weight tile state.
    reg [1:0]  w_bank_full;
    reg        wr_bank;
    reg        rd_bank;
    reg [BLOCK_ADDR_W-1:0] w_blk_idx;
    reg [31:0] rows_to_fetch;

    // Multi-token stationary sequencer state
    reg [31:0]      seq_row_idx;
    reg [5:0]       seq_grp_base;
    reg [GRP_W-1:0] seq_grp_idx;
    reg [BLOCK_ADDR_W-1:0] seq_blk;

    // Gearbox decode of current 34-byte Q8_0 block at bytes[271:0]
    wire [15:0]  half         = bytes[15:0];
    wire [4:0]   half_exp     = half[14:10];
    wire [10:0]  half_man     = {half_exp != 5'd0, half[9:0]};
    wire [4:0]   half_e       = (half_exp == 5'd0) ? 5'd1 : half_exp;
    wire         half_special = (half_exp == 5'd31);
    wire [17:0]  half_decoded = {half_special, half[15], half_e, half_man};
    wire [273:0] block_packed = {half_decoded, bytes[271:16]};

    // ACT / WEIGHTS gearbox progress signals
    wire can_unpack_w      = (state == WEIGHTS) && (rows_to_fetch != 32'd0) && !w_bank_full[wr_bank];
    wire need_more_w_beats = (weight_beats_in < {12'd0, expected_w_beats});

    wire emit_act = (state == ACT) && (count >= 7'd34);
    wire emit_w   = can_unpack_w && (count >= 7'd34);
    wire emit_any = emit_act || emit_w;

    wire [6:0]   count_after = emit_any ? (count - 7'd34) : count;
    wire [511:0] bytes_after = emit_any ? (bytes >> 272) : bytes;

    wire s_ready_act = (state == ACT) && (act_tok_beats < expected_act_row_beats) && (count_after <= 7'd48);
    wire s_ready_w   = can_unpack_w && need_more_w_beats && (count_after <= 7'd48);
    assign s_ready   = s_ready_act || s_ready_w;

    wire accept = s_valid && s_ready;

    wire cfg_ok = batch_len != 6'd0 && {26'd0, batch_len} <= MAX_BATCH[31:0] &&
                  blocks != 0 && blocks <= MAX_BLOCK_COUNT;

    // Advance one block per cycle when the read bank holds a complete row.
    wire seq_fire     = ((state == WEIGHTS) || (state == DRAIN)) && w_bank_full[rd_bank] && (seq_row_idx < rows_r);
    wire seq_last_blk = (seq_blk == last_block);
    wire seq_last_grp = (({26'd0, seq_grp_base} + TOK_LANES[31:0]) >= {26'd0, batch_len_r});

    // Ping-pong bank set/clear signals
    wire w_last_blk = (w_blk_idx == last_block);
    wire set_bank0  = emit_w && w_last_blk && (wr_bank == 1'b0);
    wire set_bank1  = emit_w && w_last_blk && (wr_bank == 1'b1);
    wire clr_bank0  = seq_fire && seq_last_blk && seq_last_grp && (rd_bank == 1'b0);
    wire clr_bank1  = seq_fire && seq_last_blk && seq_last_grp && (rd_bank == 1'b1);

    // Ping-pong weight tile SRAM.
    wire [BLOCK_ADDR_W:0] w_waddr = {wr_bank, w_blk_idx};
    wire [BLOCK_ADDR_W:0] w_raddr = {rd_bank, seq_blk};
    wire [273:0] w_rdata;

    prefill_ws_sdp_ram #(
        .ADDR_W(BLOCK_ADDR_W + 1),
        .DATA_W(274)
    ) u_weight_tile_ram (
        .clk  (clk),
        .we   (emit_w),
        .waddr(w_waddr),
        .wdata(block_packed),
        .raddr(w_raddr),
        .rdata(w_rdata)
    );

    // Banked Prompt Activation Tile SRAM (TOK_LANES banks)
    wire [ACT_ADDR_W-1:0] act_waddr;
    wire [ACT_ADDR_W-1:0] act_raddr;
    generate
        if (MAX_GROUPS <= 1) begin : gen_act_addr_single_grp
            assign act_waddr = act_blk_idx;
            assign act_raddr = seq_blk;
        end else begin : gen_act_addr_multi_grp
            assign act_waddr = {act_wr_grp, act_blk_idx};
            assign act_raddr = {seq_grp_idx, seq_blk};
        end
    endgenerate

    wire [273:0] act_rdata [0:TOK_LANES-1];
    genvar gl;
    generate
        for (gl = 0; gl < TOK_LANES; gl = gl + 1) begin : gen_act_ram
            wire lane_we = emit_act && (act_wr_lane == gl[5:0]);
            prefill_ws_sdp_ram #(
                .ADDR_W(ACT_ADDR_W),
                .DATA_W(274)
            ) u_act_ram (
                .clk  (clk),
                .we   (lane_we),
                .waddr(act_waddr),
                .wdata(block_packed),
                .raddr(act_raddr),
                .rdata(act_rdata[gl])
            );
        end
    endgenerate

    // Stage S1 (SRAM read alignment) -> Stage S2 (registered BRAM-to-DSP launch)
    reg        sram_valid;
    reg        sram_last_blk;
    reg [31:0] sram_row_idx;
    reg [5:0]  sram_grp_base;

    reg        launch_valid;
    reg        launch_last_blk;
    reg [31:0] launch_row_idx;
    reg [5:0]  launch_grp_base;
    reg [255:0] launch_w_vals;
    reg [17:0]  launch_w_scale;
    reg [255:0] launch_act_vals  [0:TOK_LANES-1];
    reg [17:0]  launch_act_scale [0:TOK_LANES-1];

    wire clear_lanes = (state == IDLE) && start && cfg_ok;

    wire [TOK_LANES-1:0]   lane_pipe_busy;
    wire [TOK_LANES*2-1:0] lane_flags_bus;

    generate
        for (gl = 0; gl < TOK_LANES; gl = gl + 1) begin : gen_q40_lanes
            wire [31:0] lane_tok_u32 = {26'd0, launch_grp_base} + gl[31:0];
            wire        lane_in_val  = launch_valid && (lane_tok_u32 < {26'd0, batch_len_r});

            prefill_ws_q40_lane u_q40_lane (
                .clk        (clk),
                .resetn     (resetn),
                .clear_state(clear_lanes),
                .in_valid   (lane_in_val),
                .in_last    (launch_last_blk),
                .in_row_idx (launch_row_idx),
                .in_tok_idx (lane_tok_u32[5:0]),
                .weights    (launch_w_vals),
                .wscale     (launch_w_scale),
                .activations(launch_act_vals[gl]),
                .xscale     (launch_act_scale[gl]),
                .m_valid    (m_valid[gl]),
                .m_row_idx  (m_row_index[gl*32 +: 32]),
                .m_tok_idx  (m_tok_index[gl*6  +: 6]),
                .m_value    (m_value[gl*64     +: 64]),
                .flags      (lane_flags_bus[gl*2 +: 2]),
                .pipe_busy  (lane_pipe_busy[gl])
            );
        end
    endgenerate

    // Combinational reductions across TOK_LANES outputs
    reg [1:0]  flags_or;
    reg [31:0] valid_popcount;
    reg        row_completed_pulse;
    integer li;

    always @(*) begin
        flags_or            = 2'b00;
        valid_popcount      = 32'd0;
        row_completed_pulse = 1'b0;
        for (li = 0; li < TOK_LANES; li = li + 1) begin
            flags_or = flags_or | lane_flags_bus[li*2 +: 2];
            if (m_valid[li]) begin
                valid_popcount = valid_popcount + 32'd1;
                if (m_tok_index[li*6 +: 6] == (batch_len_r - 6'd1))
                    row_completed_pulse = 1'b1;
            end
        end
    end
    assign flags = flags_or;

    wire all_pipes_empty = !sram_valid && !launch_valid && (lane_pipe_busy == {TOK_LANES{1'b0}});

    integer lj;
    always @(posedge clk) begin
        if (!resetn) begin
            state                          <= IDLE;
            busy                           <= 1'b0;
            done                           <= 1'b0;
            err_cfg                        <= 1'b0;
            batch_len_r                    <= 6'd1;
            rows_r                         <= 32'd0;
            base_r                         <= 32'd0;
            expected_w_beats               <= 20'd0;
            expected_act_row_beats         <= 8'd0;
            last_block                     <= 0;
            bytes                          <= 512'd0;
            count                          <= 7'd0;
            act_tok_beats                  <= 8'd0;
            act_tok_idx                    <= 6'd0;
            act_wr_lane                    <= 6'd0;
            act_wr_grp                     <= {GRP_W{1'b0}};
            act_blk_idx                    <= 0;
            w_bank_full                    <= 2'b00;
            wr_bank                        <= 1'b0;
            rd_bank                        <= 1'b0;
            w_blk_idx                      <= 0;
            rows_to_fetch                  <= 32'd0;
            seq_row_idx                    <= 32'd0;
            seq_grp_base                   <= 6'd0;
            seq_grp_idx                    <= {GRP_W{1'b0}};
            seq_blk                        <= 0;
            sram_valid                     <= 1'b0;
            sram_last_blk                  <= 1'b0;
            sram_row_idx                   <= 32'd0;
            sram_grp_base                  <= 6'd0;
            launch_valid                   <= 1'b0;
            launch_last_blk                <= 1'b0;
            launch_row_idx                 <= 32'd0;
            launch_grp_base                <= 6'd0;
            launch_w_vals                  <= 256'd0;
            launch_w_scale                 <= 18'd0;
            for (lj = 0; lj < TOK_LANES; lj = lj + 1) begin
                launch_act_vals[lj]  <= 256'd0;
                launch_act_scale[lj] <= 18'd0;
            end
            rows_done                      <= 32'd0;
            outputs_emitted                <= 32'd0;
            beats_in                       <= 32'd0;
            act_beats_in                   <= 32'd0;
            weight_beats_in                <= 32'd0;
            busy_cycles                    <= 32'd0;
            stall_source_cycles            <= 32'd0;
            stall_wbuf_backpressure_cycles <= 32'd0;
            compute_active_cycles          <= 32'd0;
        end else begin
            done <= 1'b0;

            if (busy) begin
                busy_cycles     <= busy_cycles + 32'd1;
                outputs_emitted <= outputs_emitted + valid_popcount;
                if (row_completed_pulse)
                    rows_done <= rows_done + 32'd1;
            end

            // Ping-pong bank occupancy updates
            if (set_bank0)
                w_bank_full[0] <= 1'b1;
            else if (clr_bank0)
                w_bank_full[0] <= 1'b0;

            if (set_bank1)
                w_bank_full[1] <= 1'b1;
            else if (clr_bank1)
                w_bank_full[1] <= 1'b0;

            // Stage S1 & S2 launch pipeline
            sram_valid <= seq_fire;
            if (seq_fire) begin
                sram_last_blk <= seq_last_blk;
                sram_row_idx  <= base_r + seq_row_idx;
                sram_grp_base <= seq_grp_base;
                compute_active_cycles <= compute_active_cycles + 32'd1;

                if (seq_last_blk) begin
                    seq_blk <= 0;
                    if (seq_last_grp) begin
                        seq_grp_base <= 6'd0;
                        seq_grp_idx  <= {GRP_W{1'b0}};
                        seq_row_idx  <= seq_row_idx + 32'd1;
                        rd_bank      <= ~rd_bank;
                    end else begin
                        seq_grp_base <= seq_grp_base + TOK_LANES[5:0];
                        seq_grp_idx  <= seq_grp_idx + {{(GRP_W-1){1'b0}}, 1'b1};
                    end
                end else begin
                    seq_blk <= seq_blk + 1'b1;
                end
            end

            launch_valid <= sram_valid;
            if (sram_valid) begin
                launch_last_blk <= sram_last_blk;
                launch_row_idx  <= sram_row_idx;
                launch_grp_base <= sram_grp_base;
                launch_w_vals   <= w_rdata[255:0];
                launch_w_scale  <= w_rdata[273:256];
                for (lj = 0; lj < TOK_LANES; lj = lj + 1) begin
                    launch_act_vals[lj]  <= act_rdata[lj][255:0];
                    launch_act_scale[lj] <= act_rdata[lj][273:256];
                end
            end

            case (state)
                IDLE: begin
                    if (start) begin
                        rows_done                      <= 32'd0;
                        outputs_emitted                <= 32'd0;
                        beats_in                       <= 32'd0;
                        act_beats_in                   <= 32'd0;
                        weight_beats_in                <= 32'd0;
                        busy_cycles                    <= 32'd0;
                        stall_source_cycles            <= 32'd0;
                        stall_wbuf_backpressure_cycles <= 32'd0;
                        compute_active_cycles          <= 32'd0;
                        bytes                          <= 512'd0;
                        count                          <= 7'd0;
                        act_tok_beats                  <= 8'd0;
                        act_tok_idx                    <= 6'd0;
                        act_wr_lane                    <= 6'd0;
                        act_wr_grp                     <= {GRP_W{1'b0}};
                        act_blk_idx                    <= 0;
                        w_bank_full                    <= 2'b00;
                        wr_bank                        <= 1'b0;
                        rd_bank                        <= 1'b0;
                        w_blk_idx                      <= 0;
                        seq_row_idx                    <= 32'd0;
                        seq_grp_base                   <= 6'd0;
                        seq_grp_idx                    <= {GRP_W{1'b0}};
                        seq_blk                        <= 0;

                        if (!cfg_ok) begin
                            err_cfg <= 1'b1;
                            done    <= 1'b1;
                            busy    <= 1'b0;
                        end else begin
                            err_cfg          <= 1'b0;
                            busy             <= 1'b1;
                            batch_len_r      <= batch_len;
                            rows_r           <= rows;
                            base_r           <= row_base;
                            rows_to_fetch    <= rows;
                            expected_w_beats <= total_weight_beats;
                            expected_act_row_beats <= activation_row_beats;
                            last_block <= last_requested_block[BLOCK_ADDR_W-1:0];
                            state            <= ACT;
                        end
                    end
                end

                ACT: begin
                    if (s_ready_act && !s_valid)
                        stall_source_cycles <= stall_source_cycles + 32'd1;

                    bytes <= accept ? (bytes_after | ({384'b0, s_data} << {count_after[5:0], 3'b000})) : bytes_after;
                    count <= accept ? (count_after + 7'd16) : count_after;

                    if (accept) begin
                        beats_in      <= beats_in + 32'd1;
                        act_beats_in  <= act_beats_in + 32'd1;
                        act_tok_beats <= act_tok_beats + 1'b1;
                    end

                    if (emit_act) begin
                        if (act_blk_idx == last_block) begin
                            // Drop the activation slot's final pad bytes.
                            bytes         <= 512'd0;
                            count         <= 7'd0;
                            act_blk_idx   <= 0;
                            act_tok_beats <= 8'd0;

                            if ((act_tok_idx + 6'd1) == batch_len_r) begin
                                state <= (rows_r == 32'd0) ? DRAIN : WEIGHTS;
                            end else begin
                                act_tok_idx <= act_tok_idx + 6'd1;
                                if ((act_wr_lane + 6'd1) == TOK_LANES[5:0]) begin
                                    act_wr_lane <= 6'd0;
                                    act_wr_grp  <= act_wr_grp + {{(GRP_W-1){1'b0}}, 1'b1};
                                end else begin
                                    act_wr_lane <= act_wr_lane + 6'd1;
                                end
                            end
                        end else begin
                            act_blk_idx <= act_blk_idx + 1'b1;
                        end
                    end
                end

                WEIGHTS: begin
                    if (s_ready_w && !s_valid)
                        stall_source_cycles <= stall_source_cycles + 32'd1;
                    if (need_more_w_beats && s_valid && !can_unpack_w)
                        stall_wbuf_backpressure_cycles <= stall_wbuf_backpressure_cycles + 32'd1;

                    if (emit_w || accept) begin
                        bytes <= accept ? (bytes_after | ({384'b0, s_data} << {count_after[5:0], 3'b000})) : bytes_after;
                        count <= accept ? (count_after + 7'd16) : count_after;
                    end

                    if (accept) begin
                        beats_in        <= beats_in + 32'd1;
                        weight_beats_in <= weight_beats_in + 32'd1;
                    end

                    if (emit_w) begin
                        if (w_last_blk) begin
                            w_blk_idx     <= 0;
                            wr_bank       <= ~wr_bank;
                            rows_to_fetch <= rows_to_fetch - 32'd1;
                            if (rows_to_fetch == 32'd1)
                                state <= DRAIN;
                        end else begin
                            w_blk_idx <= w_blk_idx + 1'b1;
                        end
                    end
                end

                DRAIN: begin
                    if ((seq_row_idx == rows_r) && (w_bank_full == 2'b00) && all_pipes_empty) begin
                        state <= IDLE;
                        busy  <= 1'b0;
                        done  <= 1'b1;
                    end
                end

                default: begin
                    state <= IDLE;
                    busy  <= 1'b0;
                end
            endcase
        end
    end

endmodule

`default_nettype wire
