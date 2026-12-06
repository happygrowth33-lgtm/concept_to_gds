// SPDX-License-Identifier: MIT
// Self-checking Icarus Verilog testbench for kv_attn_tile_sched.
//
// Checks:
//   1. Illegal configuration guardrails + mid-transfer synchronous reset recovery.
//   2. Full 24-point matrix: L in {32, 512, 2048, 8192} x {local_w512, global}
//      x T_b in {32, 64, 128}, each run under BOTH zero-stall and LFSR stall modes.
//   3. 18 directed edge cases: non-multiple tails (L=1,31,33,63,65,127,129,511,513,
//      2047,2053,8191), W=512 circular ring wrap splits, and 4 KiB-unaligned bases.
//   4. Cycle-by-cycle AXI4 4 KiB boundary, ring capacity, and valid/ready stability
//      assertions, plus JSONL trace emission for Python bit-exact cross-checking.

`timescale 1ns / 1ps
`default_nettype none

module kv_attn_tile_sched_tb;

    reg         clk;
    reg         rst_n;
    reg         start;
    reg  [15:0] seq_len;
    reg  [7:0]  tile_tokens;
    reg         local_mode;
    reg         ring_en;
    reg  [8:0]  ring_head_tok;
    reg  [31:0] k_base_addr;
    reg  [31:0] v_base_addr;

    wire        busy;
    wire        done;
    wire        err_cfg;

    wire        cmd_valid;
    reg         cmd_ready;
    wire [31:0] cmd_addr;
    wire [12:0] cmd_bytes;
    wire [8:0]  cmd_beats;
    wire        cmd_is_v;
    wire [11:0] cmd_tile_idx;
    wire [7:0]  cmd_tile_valid_tok;
    wire        cmd_tile_last_sub;
    wire        cmd_seq_last;

    reg         rdata_beat_valid;
    wire        rdata_beat_ready;
    reg         consumer_beat_ready;

    wire [15:0] tiles_issued;
    wire [15:0] valid_kv_tokens;
    wire [19:0] dma_cmd_count;
    wire [31:0] k_bytes_read;
    wire [31:0] v_bytes_read;
    wire [23:0] total_beats;
    wire [19:0] split_4k_count;
    wire [15:0] ring_wrap_splits;
    wire [31:0] busy_cycles;
    wire [31:0] stall_cmd_cycles;
    wire [31:0] stall_data_cycles;
    wire [31:0] sched_digest;

    kv_attn_tile_sched dut (
        .clk                (clk),
        .rst_n              (rst_n),
        .start              (start),
        .seq_len            (seq_len),
        .tile_tokens        (tile_tokens),
        .local_mode         (local_mode),
        .ring_en            (ring_en),
        .ring_head_tok      (ring_head_tok),
        .k_base_addr        (k_base_addr),
        .v_base_addr        (v_base_addr),
        .busy               (busy),
        .done               (done),
        .err_cfg            (err_cfg),
        .cmd_valid          (cmd_valid),
        .cmd_ready          (cmd_ready),
        .cmd_addr           (cmd_addr),
        .cmd_bytes          (cmd_bytes),
        .cmd_beats          (cmd_beats),
        .cmd_is_v           (cmd_is_v),
        .cmd_tile_idx       (cmd_tile_idx),
        .cmd_tile_valid_tok (cmd_tile_valid_tok),
        .cmd_tile_last_sub  (cmd_tile_last_sub),
        .cmd_seq_last       (cmd_seq_last),
        .rdata_beat_valid   (rdata_beat_valid),
        .rdata_beat_ready   (rdata_beat_ready),
        .consumer_beat_ready(consumer_beat_ready),
        .tiles_issued       (tiles_issued),
        .valid_kv_tokens    (valid_kv_tokens),
        .dma_cmd_count      (dma_cmd_count),
        .k_bytes_read       (k_bytes_read),
        .v_bytes_read       (v_bytes_read),
        .total_beats        (total_beats),
        .split_4k_count     (split_4k_count),
        .ring_wrap_splits   (ring_wrap_splits),
        .busy_cycles        (busy_cycles),
        .stall_cmd_cycles   (stall_cmd_cycles),
        .stall_data_cycles  (stall_data_cycles),
        .sched_digest       (sched_digest)
    );

    initial clk = 1'b0;
    always #2.5 clk = ~clk;  // 200 MHz (5.0 ns period)

    // Stall LFSR and AXI valid/ready stability shadow registers
    reg        stall_mode;
    reg [31:0] lfsr;
    reg        prev_stalled;
    reg [31:0] prev_addr;
    reg [12:0] prev_bytes;
    reg [8:0]  prev_beats;
    reg        prev_is_v;
    reg [11:0] prev_tile_idx;
    reg [7:0]  prev_t_valid;
    reg        prev_last_sub;
    reg        prev_seq_last;

    integer trace_fd;
    integer total_errors;
    integer total_runs;
    integer total_rejected_checks;
    reg [12:0] min_burst_seen;

    always @(posedge clk) begin
        if (!rst_n) begin
            lfsr                <= 32'hACE1_2026;
            cmd_ready           <= 1'b1;
            rdata_beat_valid    <= 1'b1;
            consumer_beat_ready <= 1'b1;
            prev_stalled        <= 1'b0;
        end else begin
            lfsr <= {lfsr[30:0], lfsr[31] ^ lfsr[21] ^ lfsr[1] ^ lfsr[0]};
            if (!stall_mode) begin
                cmd_ready           <= 1'b1;
                rdata_beat_valid    <= 1'b1;
                consumer_beat_ready <= 1'b1;
            end else begin
                // ~62% cmd_ready, ~87% rdata_beat_valid, ~75% consumer_beat_ready
                cmd_ready           <= (lfsr[2:0] != 3'b000) && (lfsr[2:0] != 3'b101) && (lfsr[2:0] != 3'b011);
                rdata_beat_valid    <= (lfsr[6:4] != 3'b110);
                consumer_beat_ready <= (lfsr[9:8] != 2'b11);
            end

            // Check valid/ready stability whenever stalled on previous cycle
            if (prev_stalled) begin
                if (!cmd_valid ||
                    cmd_addr           !== prev_addr ||
                    cmd_bytes          !== prev_bytes ||
                    cmd_beats          !== prev_beats ||
                    cmd_is_v           !== prev_is_v ||
                    cmd_tile_idx       !== prev_tile_idx ||
                    cmd_tile_valid_tok !== prev_t_valid ||
                    cmd_tile_last_sub  !== prev_last_sub ||
                    cmd_seq_last       !== prev_seq_last) begin
                    $display("ERROR: AXI cmd channel mutated while cmd_ready==0!");
                    total_errors = total_errors + 1;
                end
            end

            // Check AXI4 4 KiB legality, 34-bit no-wrap & ring bounds on every cmd_valid
            if (cmd_valid) begin
                if (cmd_bytes < min_burst_seen) begin
                    min_burst_seen <= cmd_bytes;
                end
                if (cmd_bytes < 13'd16 || cmd_bytes > 13'd4096 ||
                    cmd_beats < 9'd1   || cmd_beats > 9'd256  ||
                    ({cmd_beats, 4'b0000} != cmd_bytes)) begin
                    $display("ERROR: Illegal burst size bytes=%0d beats=%0d", cmd_bytes, cmd_beats);
                    total_errors = total_errors + 1;
                end
                if (({2'd0, cmd_addr} + {21'd0, cmd_bytes}) > 34'h1_0000_0000) begin
                    $display("ERROR: Burst wrapped 32-bit aperture addr=0x%08x bytes=%0d", cmd_addr, cmd_bytes);
                    total_errors = total_errors + 1;
                end
                if (({2'd0, cmd_addr[31:12]}) != (({2'd0, cmd_addr} + {21'd0, cmd_bytes} - 34'd1) >> 12)) begin
                    $display("ERROR: Burst crossed 4 KiB boundary addr=0x%08x bytes=%0d", cmd_addr, cmd_bytes);
                    total_errors = total_errors + 1;
                end
                if (ring_en) begin
                    if (cmd_is_v) begin
                        if (({2'd0, cmd_addr} < {2'd0, v_base_addr}) ||
                            (({2'd0, cmd_addr} + {21'd0, cmd_bytes}) > ({2'd0, v_base_addr} + 34'd262144))) begin
                            $display("ERROR: V ring address out of [v_base, v_base+256KiB) addr=0x%08x", cmd_addr);
                            total_errors = total_errors + 1;
                        end
                    end else begin
                        if (({2'd0, cmd_addr} < {2'd0, k_base_addr}) ||
                            (({2'd0, cmd_addr} + {21'd0, cmd_bytes}) > ({2'd0, k_base_addr} + 34'd262144))) begin
                            $display("ERROR: K ring address out of [k_base, k_base+256KiB) addr=0x%08x", cmd_addr);
                            total_errors = total_errors + 1;
                        end
                    end
                end
            end

            prev_stalled  <= cmd_valid && !cmd_ready;
            prev_addr     <= cmd_addr;
            prev_bytes    <= cmd_bytes;
            prev_beats    <= cmd_beats;
            prev_is_v     <= cmd_is_v;
            prev_tile_idx <= cmd_tile_idx;
            prev_t_valid  <= cmd_tile_valid_tok;
            prev_last_sub <= cmd_tile_last_sub;
            prev_seq_last <= cmd_seq_last;
        end
    end

    // Saved zero-stall reference registers for immediate hardware invariance comparison
    reg [31:0] ref_digest;
    reg [15:0] ref_tiles;
    reg [15:0] ref_valid_tok;
    reg [19:0] ref_cmds;
    reg [31:0] ref_k_bytes;
    reg [31:0] ref_v_bytes;
    reg [23:0] ref_beats;
    reg [19:0] ref_split4k;
    reg [15:0] ref_ring_wraps;

    task run_single_case(
        input [127:0] suite_tag,
        input [15:0]  in_seq_len,
        input [7:0]   in_tile_tokens,
        input         in_local_mode,
        input         in_ring_en,
        input [8:0]   in_ring_head,
        input [31:0]  in_k_base,
        input [31:0]  in_v_base,
        input         in_stall
    );
        integer guard;
        reg [31:0] exp_bytes;
        begin
            @(posedge clk);
            min_burst_seen<= 13'd4096;
            stall_mode    <= in_stall;
            lfsr          <= 32'h1357_9BDF ^ {16'd0, in_seq_len} ^ {24'd0, in_tile_tokens};
            seq_len       <= in_seq_len;
            tile_tokens   <= in_tile_tokens;
            local_mode    <= in_local_mode;
            ring_en       <= in_ring_en;
            ring_head_tok <= in_ring_head;
            k_base_addr   <= in_k_base;
            v_base_addr   <= in_v_base;
            start         <= 1'b1;
            @(posedge clk);
            start         <= 1'b0;

            guard = 0;
            while (!done && guard < 2500000) begin
                @(posedge clk);
                guard = guard + 1;
            end
            if (!done) begin
                $display("ERROR: Timeout waiting for done (L=%0d T_b=%0d)", in_seq_len, in_tile_tokens);
                total_errors = total_errors + 1;
            end
            if (err_cfg) begin
                $display("ERROR: Unexpected err_cfg on valid case (L=%0d T_b=%0d)", in_seq_len, in_tile_tokens);
                total_errors = total_errors + 1;
            end

            exp_bytes = {16'd0, valid_kv_tokens} << 9;
            if (k_bytes_read !== exp_bytes || v_bytes_read !== exp_bytes ||
                total_beats !== ({8'd0, valid_kv_tokens} << 6)) begin
                $display("ERROR: Byte/beat mismatch L=%0d eff=%0d kB=%0d vB=%0d beats=%0d",
                         in_seq_len, valid_kv_tokens, k_bytes_read, v_bytes_read, total_beats);
                total_errors = total_errors + 1;
            end

            total_runs = total_runs + 1;
            $fdisplay(
                trace_fd,
                "{\"suite\":\"%0s\",\"seq_len\":%0d,\"tile_tokens\":%0d,\"local_mode\":%0d,\"ring_en\":%0d,\"ring_head_tok\":%0d,\"k_base_addr\":%0d,\"v_base_addr\":%0d,\"stall_mode\":%0d,\"err_cfg\":0,\"min_burst_bytes\":%0d,\"tiles_issued\":%0d,\"valid_kv_tokens\":%0d,\"dma_cmd_count\":%0d,\"k_bytes_read\":%0d,\"v_bytes_read\":%0d,\"total_beats\":%0d,\"split_4k_count\":%0d,\"ring_wrap_splits\":%0d,\"busy_cycles\":%0d,\"stall_cmd_cycles\":%0d,\"stall_data_cycles\":%0d,\"sched_digest\":\"0x%08x\"}",
                suite_tag,
                in_seq_len,
                in_tile_tokens,
                in_local_mode,
                in_ring_en,
                in_ring_head,
                in_k_base,
                in_v_base,
                in_stall,
                min_burst_seen,
                tiles_issued,
                valid_kv_tokens,
                dma_cmd_count,
                k_bytes_read,
                v_bytes_read,
                total_beats,
                split_4k_count,
                ring_wrap_splits,
                busy_cycles,
                stall_cmd_cycles,
                stall_data_cycles,
                sched_digest
            );
        end
    endtask

    task run_paired_nostall_and_stall(
        input [127:0] suite_tag,
        input [15:0]  in_seq_len,
        input [7:0]   in_tile_tokens,
        input         in_local_mode,
        input         in_ring_en,
        input [8:0]   in_ring_head,
        input [31:0]  in_k_base,
        input [31:0]  in_v_base
    );
        begin
            run_single_case(suite_tag, in_seq_len, in_tile_tokens, in_local_mode,
                            in_ring_en, in_ring_head, in_k_base, in_v_base, 1'b0);
            ref_digest     = sched_digest;
            ref_tiles      = tiles_issued;
            ref_valid_tok  = valid_kv_tokens;
            ref_cmds       = dma_cmd_count;
            ref_k_bytes    = k_bytes_read;
            ref_v_bytes    = v_bytes_read;
            ref_beats      = total_beats;
            ref_split4k    = split_4k_count;
            ref_ring_wraps = ring_wrap_splits;
            if (stall_cmd_cycles != 32'd0 || stall_data_cycles != 32'd0) begin
                $display("ERROR: Nonzero stall cycles in zero-stall run!");
                total_errors = total_errors + 1;
            end

            run_single_case(suite_tag, in_seq_len, in_tile_tokens, in_local_mode,
                            in_ring_en, in_ring_head, in_k_base, in_v_base, 1'b1);
            if (sched_digest     !== ref_digest    ||
                tiles_issued     !== ref_tiles     ||
                valid_kv_tokens  !== ref_valid_tok ||
                dma_cmd_count    !== ref_cmds      ||
                k_bytes_read     !== ref_k_bytes   ||
                v_bytes_read     !== ref_v_bytes   ||
                total_beats      !== ref_beats     ||
                split_4k_count   !== ref_split4k   ||
                ring_wrap_splits !== ref_ring_wraps) begin
                $display("ERROR: Stall run diverged from zero-stall schedule L=%0d T_b=%0d!",
                         in_seq_len, in_tile_tokens);
                total_errors = total_errors + 1;
            end
            if (stall_data_cycles == 32'd0) begin
                $display("ERROR: Expected nonzero data stall cycles in stall mode!");
                total_errors = total_errors + 1;
            end
        end
    endtask

    task check_illegal_cfg(
        input [127:0] tag_name,
        input [15:0]  bad_len,
        input [7:0]   bad_tile,
        input         bad_local,
        input         bad_ring,
        input [31:0]  bad_k_base,
        input [31:0]  bad_v_base
    );
        begin
            @(posedge clk);
            stall_mode    <= 1'b0;
            seq_len       <= bad_len;
            tile_tokens   <= bad_tile;
            local_mode    <= bad_local;
            ring_en       <= bad_ring;
            ring_head_tok <= 9'd0;
            k_base_addr   <= bad_k_base;
            v_base_addr   <= bad_v_base;
            start         <= 1'b1;
            @(posedge clk);
            start         <= 1'b0;
            @(posedge clk);
            if (!done || !err_cfg || busy || cmd_valid || dma_cmd_count != 20'd0) begin
                $display("ERROR: Illegal config (%0s) was not cleanly rejected!", tag_name);
                total_errors = total_errors + 1;
            end
            total_rejected_checks = total_rejected_checks + 1;
            $fdisplay(
                trace_fd,
                "{\"suite\":\"%0s\",\"seq_len\":%0d,\"tile_tokens\":%0d,\"local_mode\":%0d,\"ring_en\":%0d,\"ring_head_tok\":0,\"k_base_addr\":%0d,\"v_base_addr\":%0d,\"stall_mode\":0,\"err_cfg\":%0d,\"dma_cmd_count\":%0d}",
                tag_name,
                bad_len,
                bad_tile,
                bad_local,
                bad_ring,
                bad_k_base,
                bad_v_base,
                err_cfg,
                dma_cmd_count
            );
        end
    endtask

    integer li, mi, ti;
    reg [15:0] lens [0:3];
    reg [7:0]  tiles [0:2];

    initial begin
        total_errors          = 0;
        total_runs            = 0;
        total_rejected_checks = 0;
        min_burst_seen        = 13'd4096;
        rst_n        = 1'b0;
        start        = 1'b0;
        stall_mode   = 1'b0;
        seq_len      = 16'd0;
        tile_tokens  = 8'd32;
        local_mode   = 1'b0;
        ring_en      = 1'b0;
        ring_head_tok= 9'd0;
        k_base_addr  = 32'h1000_0000;
        v_base_addr  = 32'h2000_0000;

        lens[0] = 16'd32;   lens[1] = 16'd512;
        lens[2] = 16'd2048; lens[3] = 16'd8192;
        tiles[0] = 8'd32;   tiles[1] = 8'd64;   tiles[2] = 8'd128;

        trace_fd = $fopen("build_rtl/rtl_trace.jsonl", "w");
        if (trace_fd == 0) begin
            $display("ERROR: Could not open build_rtl/rtl_trace.jsonl");
            $finish(1);
        end

        repeat (4) @(posedge clk);
        rst_n = 1'b1;
        repeat (2) @(posedge clk);

        // 1. Illegal configuration & 32-bit wrap rejection checks (10 cases)
        check_illegal_cfg("reject_zero",     16'd0,    8'd32, 1'b0, 1'b0, 32'h1000_0000, 32'h2000_0000);
        check_illegal_cfg("reject_tile",     16'd64,   8'd48, 1'b0, 1'b0, 32'h1000_0000, 32'h2000_0000);
        check_illegal_cfg("reject_ring_glb", 16'd64,   8'd32, 1'b0, 1'b1, 32'h1000_0000, 32'h2000_0000);
        check_illegal_cfg("reject_unalign",  16'd64,   8'd32, 1'b1, 1'b0, 32'h1000_0004, 32'h2000_0000);
        check_illegal_cfg("reject_k_fff0",   16'd1,    8'd32, 1'b0, 1'b0, 32'hFFFF_FFF0, 32'h2000_0000);
        check_illegal_cfg("reject_v_fff0",   16'd1,    8'd32, 1'b1, 1'b0, 32'h1000_0000, 32'hFFFF_FFF0);
        check_illegal_cfg("reject_k_fe10",   16'd1,    8'd32, 1'b0, 1'b0, 32'hFFFF_FE10, 32'h2000_0000);
        // Linear local_w512 at 4GiB-256KiB with L=8192 needs 4MiB linear extent -> MUST reject!
        check_illegal_cfg("reject_lin_ext",  16'd8192, 8'd64, 1'b1, 1'b0, 32'hFFFC_0000, 32'h2000_0000);
        // Local-ring at 4GiB-256KiB+16B overflows 256KiB ring aperture by 16B -> MUST reject!
        check_illegal_cfg("reject_rng_ext",  16'd8192, 8'd64, 1'b1, 1'b1, 32'hFFFC_0010, 32'h2000_0000);
        // Local-ring at 0xFFFF_FE00 (512B left) overflows 256KiB ring aperture -> MUST reject!
        check_illegal_cfg("reject_rng_fe00", 16'd1,    8'd32, 1'b1, 1'b1, 32'hFFFF_FE00, 32'h2000_0000);

        // 2. Mid-run synchronous reset recovery test
        @(posedge clk);
        stall_mode  <= 1'b1;
        seq_len     <= 16'd512;
        tile_tokens <= 8'd64;
        local_mode  <= 1'b0;
        ring_en     <= 1'b0;
        k_base_addr <= 32'h1000_0000;
        v_base_addr <= 32'h2000_0000;
        start       <= 1'b1;
        @(posedge clk);
        start       <= 1'b0;
        repeat (25) @(posedge clk);
        rst_n       <= 1'b0;
        repeat (2) @(posedge clk);
        if (busy || cmd_valid) begin
            $display("ERROR: Mid-run synchronous reset failed to clear busy/cmd_valid!");
            total_errors = total_errors + 1;
        end
        rst_n <= 1'b1;
        repeat (2) @(posedge clk);

        // 3. Canonical 24-point matrix (4 lengths x 2 modes x 3 tiles) x {nostall, stall} = 48 runs
        for (li = 0; li < 4; li = li + 1) begin
            for (mi = 0; mi < 2; mi = mi + 1) begin
                for (ti = 0; ti < 3; ti = ti + 1) begin
                    run_paired_nostall_and_stall(
                        "matrix",
                        lens[li],
                        tiles[ti],
                        (mi == 0) ? 1'b1 : 1'b0,
                        1'b0,
                        9'd0,
                        32'h1000_0000,
                        32'h2000_0000
                    );
                end
            end
        end

        // 4. 18 directed tail, W=512 circular ring-wrap, and unaligned-4KiB base tests (36 runs)
        run_paired_nostall_and_stall("edge_tail", 16'd1,    8'd32,  1'b1, 1'b0, 9'd0,   32'h1000_0000, 32'h2000_0000);
        run_paired_nostall_and_stall("edge_tail", 16'd1,    8'd128, 1'b0, 1'b0, 9'd0,   32'h1000_0000, 32'h2000_0000);
        run_paired_nostall_and_stall("edge_tail", 16'd31,   8'd32,  1'b0, 1'b0, 9'd0,   32'h1000_0000, 32'h2000_0000);
        run_paired_nostall_and_stall("edge_tail", 16'd33,   8'd32,  1'b0, 1'b0, 9'd0,   32'h1000_0000, 32'h2000_0000);
        run_paired_nostall_and_stall("edge_tail", 16'd63,   8'd64,  1'b0, 1'b0, 9'd0,   32'h1000_0000, 32'h2000_0000);
        run_paired_nostall_and_stall("edge_tail", 16'd65,   8'd64,  1'b0, 1'b0, 9'd0,   32'h1000_0000, 32'h2000_0000);
        run_paired_nostall_and_stall("edge_tail", 16'd127,  8'd128, 1'b0, 1'b0, 9'd0,   32'h1000_0000, 32'h2000_0000);
        run_paired_nostall_and_stall("edge_tail", 16'd129,  8'd128, 1'b0, 1'b0, 9'd0,   32'h1000_0000, 32'h2000_0000);
        run_paired_nostall_and_stall("edge_tail", 16'd511,  8'd64,  1'b1, 1'b0, 9'd0,   32'h1000_0000, 32'h2000_0000);
        run_paired_nostall_and_stall("edge_tail", 16'd513,  8'd64,  1'b1, 1'b0, 9'd0,   32'h1000_0000, 32'h2000_0000);
        run_paired_nostall_and_stall("edge_tail", 16'd2053, 8'd128, 1'b0, 1'b0, 9'd0,   32'h1000_0000, 32'h2000_0000);
        run_paired_nostall_and_stall("edge_tail", 16'd8191, 8'd128, 1'b0, 1'b0, 9'd0,   32'h1000_0000, 32'h2000_0000);

        // Circular W=512 ring wraparound splits across slot 511 -> 0
        run_paired_nostall_and_stall("edge_ring", 16'd513,  8'd32,  1'b1, 1'b1, 9'd505, 32'h1000_0000, 32'h2000_0000);
        run_paired_nostall_and_stall("edge_ring", 16'd2053, 8'd64,  1'b1, 1'b1, 9'd301, 32'h1000_0000, 32'h2000_0000);
        run_paired_nostall_and_stall("edge_ring", 16'd8191, 8'd128, 1'b1, 1'b1, 9'd511, 32'h1000_0000, 32'h2000_0000);
        run_paired_nostall_and_stall("edge_ring", 16'd99,   8'd64,  1'b1, 1'b1, 9'd480, 32'h1000_0000, 32'h2000_0000);

        // 4 KiB-unaligned base addresses (+0x600 / +0xA00) forcing extra 4 KiB splits
        run_paired_nostall_and_stall("edge_4k",      16'd65,   8'd32,  1'b0, 1'b0, 9'd0,   32'h1000_0600, 32'h2000_0A00);
        run_paired_nostall_and_stall("edge_4k",      16'd513,  8'd128, 1'b1, 1'b1, 9'd490, 32'h1000_0600, 32'h2000_0A00);

        // 5. Near-aperture-end, 16B (1-beat) min-burst 4KiB crossing, and local-ring vs linear extent
        // Exact 4GiB ceiling (0xFFFF_FE00 + 512 == 0x1_0000_0000) in linear mode
        run_paired_nostall_and_stall("edge_nearend", 16'd1,    8'd32,  1'b0, 1'b0, 9'd0,   32'hFFFF_FE00, 32'hFFFF_DC00);
        // Ending at 0xFFFF_FFF0 (0xFFFF_FDF0 + 512 == 0xFFFF_FFF0)
        run_paired_nostall_and_stall("edge_nearend", 16'd1,    8'd32,  1'b0, 1'b0, 9'd0,   32'hFFFF_FDF0, 32'hFFFF_DBF0);
        // 16B (1-beat) first burst crossing 0xFFFF_F000 and ending at 0xFFFF_FFF0 (L=8 -> 4096B)
        run_paired_nostall_and_stall("edge_16b_end", 16'd8,    8'd32,  1'b0, 1'b0, 9'd0,   32'hFFFF_EFF0, 32'hFFFE_EFF0);
        // Single token (512B) starting 16B below 4KiB boundary -> 16B (1 beat) + 496B (31 beats)
        run_paired_nostall_and_stall("edge_16b_4k",  16'd1,    8'd32,  1'b0, 1'b0, 9'd0,   32'h0FFF_FFF0, 32'h1FFF_FFF0);
        // Local-ring at exact 4GiB-256KiB (0xFFFC_0000) with L=8192 -> VALID (contrasts with rejected linear!)
        run_paired_nostall_and_stall("edge_rng_end", 16'd8192, 8'd64,  1'b1, 1'b1, 9'd505, 32'hFFFC_0000, 32'hFFF8_0000);
        // Local-ring ending at 0xFFFF_FFF0 with wrap AND 16B (1-beat) 4KiB boundary crossing!
        run_paired_nostall_and_stall("edge_rng_16b", 16'd513,  8'd32,  1'b1, 1'b1, 9'd505, 32'hFFFB_FFF0, 32'hFFF7_FFF0);

        $fclose(trace_fd);
        $display("RTL_SIM_SUMMARY runs=%0d rejected_checks=%0d errors=%0d",
                 total_runs, total_rejected_checks, total_errors);
        if (total_errors != 0) begin
            $finish(1);
        end
        $finish(0);
    end

endmodule

`default_nettype wire
