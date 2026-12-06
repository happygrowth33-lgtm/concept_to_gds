// SPDX-License-Identifier: MIT
// Module: kv_attn_tile_sched
//
// EXPLICIT SCOPE NOTICE:
//   Synthesizable RTL controller for Streaming KV Attention tile addressing,
//   Gemma-3 W=512 sliding-window / global clamping, 512-slot circular ring-buffer
//   wrap splitting, AXI4 4 KiB burst boundary splitting, 128-bit beat & backpressure
//   stall telemetry counters, and hardware FNV-1a 32-bit descriptor digest.
//   This module does NOT implement the full FP16/FP32 Q*K^T / online-softmax / P*V
//   arithmetic datapath (evaluated in the paired IEEE-754 offline numerical model).

`timescale 1ns / 1ps
`default_nettype none

module kv_attn_tile_sched (
    input  wire        clk,
    input  wire        rst_n,

    // Control & configuration (sampled when start && !busy)
    input  wire        start,
    input  wire [15:0] seq_len,
    input  wire [7:0]  tile_tokens,      // Supported: 32, 64, 128
    input  wire        local_mode,       // 1: W=512 sliding window, 0: global [0..seq_len-1]
    input  wire        ring_en,          // 1: 512-slot circular KV ring (requires local_mode=1)
    input  wire [8:0]  ring_head_tok,    // Oldest valid slot [0..511] when ring_en=1
    input  wire [31:0] k_base_addr,      // Must be 16-byte aligned
    input  wire [31:0] v_base_addr,      // Must be 16-byte aligned

    output reg         busy,
    output reg         done,
    output reg         err_cfg,

    // AXI4-compliant DMA burst descriptor output (512 B/token = 256 x FP16)
    output reg         cmd_valid,
    input  wire        cmd_ready,
    output reg  [31:0] cmd_addr,
    output reg  [12:0] cmd_bytes,        // 16 .. 4096 bytes, never crosses 4 KiB
    output reg  [8:0]  cmd_beats,        // 1 .. 256 (16B beats; arlen = cmd_beats - 1)
    output reg         cmd_is_v,         // 0: K burst, 1: V burst
    output reg  [11:0] cmd_tile_idx,
    output reg  [7:0]  cmd_tile_valid_tok,
    output reg         cmd_tile_last_sub,
    output reg         cmd_seq_last,

    // Returning 128-bit (16 B) DMA beat stream & consumer backpressure interface
    input  wire        rdata_beat_valid,
    output wire        rdata_beat_ready,
    input  wire        consumer_beat_ready,

    // Hardware telemetry counters & deterministic schedule digest
    output reg  [15:0] tiles_issued,
    output reg  [15:0] valid_kv_tokens,
    output reg  [19:0] dma_cmd_count,
    output reg  [31:0] k_bytes_read,
    output reg  [31:0] v_bytes_read,
    output reg  [23:0] total_beats,
    output reg  [19:0] split_4k_count,
    output reg  [15:0] ring_wrap_splits,
    output reg  [31:0] busy_cycles,
    output reg  [31:0] stall_cmd_cycles,
    output reg  [31:0] stall_data_cycles,
    output reg  [31:0] sched_digest
);

    localparam [2:0] S_IDLE        = 3'd0;
    localparam [2:0] S_SETUP_PHASE = 3'd1;
    localparam [2:0] S_PREP_BURST  = 3'd2;
    localparam [2:0] S_WAIT_CMD    = 3'd3;
    localparam [2:0] S_DRAIN_DATA  = 3'd4;

    localparam [31:0] FNV1A_BASIS = 32'h811C9DC5;
    localparam [31:0] FNV1A_PRIME = 32'h01000193;

    reg [2:0]  state;

    // Latched configuration
    reg [7:0]  tile_tokens_r;
    reg        ring_en_r;
    reg [8:0]  ring_head_r;
    reg [31:0] k_base_r;
    reg [31:0] v_base_r;
    reg [15:0] start_tok_r;
    reg [11:0] num_tiles_r;

    // Tile / phase / span progression
    reg [11:0] tile_idx_r;
    reg [15:0] tile_off_r;
    reg        phase_is_v_r;
    reg [7:0]  cur_t_valid_r;

    reg [31:0] cur_addr_r;
    reg [16:0] rem_bytes_r;
    reg        has_span1_r;
    reg [31:0] span1_addr_r;
    reg [16:0] span1_bytes_r;

    // In-flight 16-byte beats accepted at cmd handshake but not yet retired
    reg [23:0] inflight_beats;

    assign rdata_beat_ready = busy && (inflight_beats != 24'd0) && consumer_beat_ready;

    wire cmd_fire  = cmd_valid && cmd_ready;
    wire beat_fire = rdata_beat_valid && rdata_beat_ready;

    wire [23:0] add_beats = cmd_fire ? {15'd0, cmd_beats} : 24'd0;
    wire [23:0] sub_beats = beat_fire ? 24'd1 : 24'd0;
    wire [23:0] inflight_next = inflight_beats + add_beats - sub_beats;

    // Configuration validation combinational logic
    // Separate 34-bit unsigned address extent prevents 32-bit base+range wrap:
    //   - local-ring (ring_en=1): fixed 512-slot circular buffer = 262,144 B (256 KiB)
    //   - linear     (ring_en=0): [0 .. seq_len) -> seq_len * 512 B (both global & local_w512)
    wire        tile_ok  = (tile_tokens == 8'd32) || (tile_tokens == 8'd64) || (tile_tokens == 8'd128);
    wire        align_ok = (k_base_addr[3:0] == 4'd0) && (v_base_addr[3:0] == 4'd0);
    wire        mode_ok  = !(ring_en && !local_mode);
    wire [33:0] cfg_extent_bytes = ring_en ? 34'd262144 : {9'd0, seq_len, 9'd0};
    wire [33:0] k_end_34 = {2'd0, k_base_addr} + cfg_extent_bytes;
    wire [33:0] v_end_34 = {2'd0, v_base_addr} + cfg_extent_bytes;
    wire        range_ok = (k_end_34 <= 34'h1_0000_0000) && (v_end_34 <= 34'h1_0000_0000);
    wire        cfg_ok   = (seq_len != 16'd0) && tile_ok && align_ok && mode_ok && range_ok;

    wire [15:0] eff_len_w = (local_mode && (seq_len > 16'd512)) ? 16'd512 : seq_len;
    wire [15:0] start_tok_w = (local_mode && (seq_len > 16'd512)) ? (seq_len - 16'd512) : 16'd0;

    wire [16:0] ceil_num_32  = {1'b0, eff_len_w} + 17'd31;
    wire [16:0] ceil_num_64  = {1'b0, eff_len_w} + 17'd63;
    wire [16:0] ceil_num_128 = {1'b0, eff_len_w} + 17'd127;

    wire [11:0] num_tiles_w =
        (tile_tokens == 8'd32)  ? ceil_num_32[16:5] :
        (tile_tokens == 8'd64)  ? {1'b0, ceil_num_64[16:6]} :
                                  {2'd0, ceil_num_128[16:7]};

    // S_SETUP_PHASE combinational helpers
    wire [15:0] rem_tok_w = valid_kv_tokens - tile_off_r;
    wire [7:0]  t_valid_w = (rem_tok_w > {8'd0, tile_tokens_r}) ? tile_tokens_r : rem_tok_w[7:0];
    wire [31:0] base_sel_w = phase_is_v_r ? v_base_r : k_base_r;
    wire [15:0] linear_tok0_w = start_tok_r + tile_off_r;

    wire [9:0]  ring_sum_w = {1'b0, ring_head_r} + {1'b0, tile_off_r[8:0]};
    wire [8:0]  slot0_w = ring_sum_w[8:0];
    wire [9:0]  before_wrap_w = 10'd512 - {1'b0, slot0_w};
    wire        wraps_ring_w = ring_en_r && ({2'd0, t_valid_w} > before_wrap_w);
    wire [7:0]  tok_part0_w = before_wrap_w[7:0];
    wire [7:0]  tok_part1_w = t_valid_w - before_wrap_w[7:0];

    // S_PREP_BURST combinational helpers
    wire [12:0] bytes_to_4k_w = 13'd4096 - {1'b0, cur_addr_r[11:0]};
    wire        exceeds_4k_w  = (rem_bytes_r > {4'd0, bytes_to_4k_w});
    wire [12:0] burst_bytes_w = exceeds_4k_w ? bytes_to_4k_w : rem_bytes_r[12:0];
    wire [8:0]  burst_beats_w = burst_bytes_w[12:4];
    wire        last_sub_w    = (!exceeds_4k_w) && (!has_span1_r);
    wire        seq_last_w    = last_sub_w && phase_is_v_r && ((tile_idx_r + 12'd1) == num_tiles_r);

    // Descriptor 32-bit word-stride FNV-1a digest update on cmd_fire (2 x 32-bit words/cmd)
    wire [31:0] desc_word0 = cmd_addr;
    wire [31:0] desc_word1 = {
        cmd_seq_last,
        cmd_tile_last_sub,
        cmd_is_v,
        cmd_tile_idx,
        cmd_tile_valid_tok,
        cmd_beats
    };
    wire [31:0] digest_step1 = (sched_digest ^ desc_word0) * FNV1A_PRIME;
    wire [31:0] digest_step2 = (digest_step1 ^ desc_word1) * FNV1A_PRIME;

    // Suppress unused lower bits warning on burst_bytes_w[3:0] (guaranteed 0 by 16B alignment)
    wire _unused_ok = &{1'b0, burst_bytes_w[3:0], ring_sum_w[9], ceil_num_32[4:0], ceil_num_64[5:0], ceil_num_128[6:0]};

    always @(posedge clk) begin
        if (!rst_n) begin
            state              <= S_IDLE;
            busy               <= 1'b0;
            done               <= 1'b0;
            err_cfg            <= 1'b0;
            cmd_valid          <= 1'b0;
            cmd_addr           <= 32'd0;
            cmd_bytes          <= 13'd0;
            cmd_beats          <= 9'd0;
            cmd_is_v           <= 1'b0;
            cmd_tile_idx       <= 12'd0;
            cmd_tile_valid_tok <= 8'd0;
            cmd_tile_last_sub  <= 1'b0;
            cmd_seq_last       <= 1'b0;

            tile_tokens_r      <= 8'd0;
            ring_en_r          <= 1'b0;
            ring_head_r        <= 9'd0;
            k_base_r           <= 32'd0;
            v_base_r           <= 32'd0;
            start_tok_r        <= 16'd0;
            num_tiles_r        <= 12'd0;

            tile_idx_r         <= 12'd0;
            tile_off_r         <= 16'd0;
            phase_is_v_r       <= 1'b0;
            cur_t_valid_r      <= 8'd0;
            cur_addr_r         <= 32'd0;
            rem_bytes_r        <= 17'd0;
            has_span1_r        <= 1'b0;
            span1_addr_r       <= 32'd0;
            span1_bytes_r      <= 17'd0;
            inflight_beats     <= 24'd0;

            tiles_issued       <= 16'd0;
            valid_kv_tokens    <= 16'd0;
            dma_cmd_count      <= 20'd0;
            k_bytes_read       <= 32'd0;
            v_bytes_read       <= 32'd0;
            total_beats        <= 24'd0;
            split_4k_count     <= 20'd0;
            ring_wrap_splits   <= 16'd0;
            busy_cycles        <= 32'd0;
            stall_cmd_cycles   <= 32'd0;
            stall_data_cycles  <= 32'd0;
            sched_digest       <= FNV1A_BASIS;
        end else begin
            done <= 1'b0;

            if (busy) begin
                busy_cycles    <= busy_cycles + 32'd1;
                inflight_beats <= inflight_next;

                if (beat_fire) begin
                    total_beats <= total_beats + 24'd1;
                end
                if ((inflight_beats != 24'd0) && rdata_beat_valid && !consumer_beat_ready) begin
                    stall_data_cycles <= stall_data_cycles + 32'd1;
                end
            end

            case (state)
                S_IDLE: begin
                    cmd_valid <= 1'b0;
                    if (start) begin
                        tiles_issued      <= 16'd0;
                        dma_cmd_count     <= 20'd0;
                        k_bytes_read      <= 32'd0;
                        v_bytes_read      <= 32'd0;
                        total_beats       <= 24'd0;
                        split_4k_count    <= 20'd0;
                        ring_wrap_splits  <= 16'd0;
                        busy_cycles       <= 32'd0;
                        stall_cmd_cycles  <= 32'd0;
                        stall_data_cycles <= 32'd0;
                        sched_digest      <= FNV1A_BASIS;
                        inflight_beats    <= 24'd0;

                        if (!cfg_ok) begin
                            valid_kv_tokens <= 16'd0;
                            err_cfg         <= 1'b1;
                            done            <= 1'b1;
                            busy            <= 1'b0;
                        end else begin
                            err_cfg         <= 1'b0;
                            busy            <= 1'b1;
                            tile_tokens_r   <= tile_tokens;
                            ring_en_r       <= ring_en;
                            ring_head_r     <= ring_head_tok;
                            k_base_r        <= k_base_addr;
                            v_base_r        <= v_base_addr;
                            start_tok_r     <= start_tok_w;
                            valid_kv_tokens <= eff_len_w;
                            num_tiles_r     <= num_tiles_w;

                            tile_idx_r      <= 12'd0;
                            tile_off_r      <= 16'd0;
                            phase_is_v_r    <= 1'b0;
                            state           <= S_SETUP_PHASE;
                        end
                    end
                end

                S_SETUP_PHASE: begin
                    cur_t_valid_r <= t_valid_w;
                    if (!phase_is_v_r) begin
                        tiles_issued <= tiles_issued + 16'd1;
                    end

                    if (!ring_en_r) begin
                        cur_addr_r    <= base_sel_w + ({16'd0, linear_tok0_w} << 9);
                        rem_bytes_r   <= {9'd0, t_valid_w} << 9;
                        has_span1_r   <= 1'b0;
                        span1_addr_r  <= 32'd0;
                        span1_bytes_r <= 17'd0;
                    end else if (!wraps_ring_w) begin
                        cur_addr_r    <= base_sel_w + ({23'd0, slot0_w} << 9);
                        rem_bytes_r   <= {9'd0, t_valid_w} << 9;
                        has_span1_r   <= 1'b0;
                        span1_addr_r  <= 32'd0;
                        span1_bytes_r <= 17'd0;
                    end else begin
                        cur_addr_r       <= base_sel_w + ({23'd0, slot0_w} << 9);
                        rem_bytes_r      <= {9'd0, tok_part0_w} << 9;
                        has_span1_r      <= 1'b1;
                        span1_addr_r     <= base_sel_w;
                        span1_bytes_r    <= {9'd0, tok_part1_w} << 9;
                        ring_wrap_splits <= ring_wrap_splits + 16'd1;
                    end
                    state <= S_PREP_BURST;
                end

                S_PREP_BURST: begin
                    if (exceeds_4k_w) begin
                        split_4k_count <= split_4k_count + 20'd1;
                    end
                    cmd_valid          <= 1'b1;
                    cmd_addr           <= cur_addr_r;
                    cmd_bytes          <= burst_bytes_w;
                    cmd_beats          <= burst_beats_w;
                    cmd_is_v           <= phase_is_v_r;
                    cmd_tile_idx       <= tile_idx_r;
                    cmd_tile_valid_tok <= cur_t_valid_r;
                    cmd_tile_last_sub  <= last_sub_w;
                    cmd_seq_last       <= seq_last_w;
                    state              <= S_WAIT_CMD;
                end

                S_WAIT_CMD: begin
                    if (!cmd_ready) begin
                        stall_cmd_cycles <= stall_cmd_cycles + 32'd1;
                    end else begin
                        cmd_valid     <= 1'b0;
                        dma_cmd_count <= dma_cmd_count + 20'd1;
                        sched_digest  <= digest_step2;
                        if (cmd_is_v) begin
                            v_bytes_read <= v_bytes_read + {19'd0, cmd_bytes};
                        end else begin
                            k_bytes_read <= k_bytes_read + {19'd0, cmd_bytes};
                        end

                        if (rem_bytes_r > {4'd0, cmd_bytes}) begin
                            cur_addr_r  <= cur_addr_r + {19'd0, cmd_bytes};
                            rem_bytes_r <= rem_bytes_r - {4'd0, cmd_bytes};
                            state       <= S_PREP_BURST;
                        end else if (has_span1_r) begin
                            cur_addr_r  <= span1_addr_r;
                            rem_bytes_r <= span1_bytes_r;
                            has_span1_r <= 1'b0;
                            state       <= S_PREP_BURST;
                        end else if (!phase_is_v_r) begin
                            phase_is_v_r <= 1'b1;
                            state        <= S_SETUP_PHASE;
                        end else if ((tile_idx_r + 12'd1) < num_tiles_r) begin
                            phase_is_v_r <= 1'b0;
                            tile_idx_r   <= tile_idx_r + 12'd1;
                            tile_off_r   <= tile_off_r + {8'd0, tile_tokens_r};
                            state        <= S_SETUP_PHASE;
                        end else begin
                            state <= S_DRAIN_DATA;
                        end
                    end
                end

                S_DRAIN_DATA: begin
                    if (inflight_next == 24'd0) begin
                        busy  <= 1'b0;
                        done  <= 1'b1;
                        state <= S_IDLE;
                    end
                end

                default: begin
                    state <= S_IDLE;
                    busy  <= 1'b0;
                end
            endcase
        end
    end

endmodule

`default_nettype wire
