`default_nettype none

// Independent bounded harness for pfl_result_dma (WB-2, WB-3 writer portion).
// Expected values come from writeback-spec.md and AXI4 rules, observed at the
// DUT ports only. No hierarchical references into the DUT.
//
// Environment assumptions:
//   * resetn is low for exactly the first sampled clock, then stays high.
//   * Exactly one start pulse, at an arbitrary later clock. clear may pulse
//     on any clock up to and including start, never afterwards.
//   * base_addr is 16-byte aligned and the rounded span ends <= 0x80000000.
//   * 1 <= total_results <= MAX_RESULTS, 1 <= batch <= 8, batch held constant.
//   * AWREADY/WREADY are unconstrained on every clock.
//   * BVALID only after that burst's AW and final W handshakes (earlier
//     clocks), then held with stable BRESP until BREADY.
module pfl_result_dma_fv #(
    parameter MAX_RESULTS = 5
) (
    input wire clk
);
    // ------------------------------------------------------------- stimulus
    (* anyconst *) reg [31:0] cmd_base;
    (* anyconst *) reg [15:0] cmd_total;
    (* anyconst *) reg [3:0]  cmd_batch;
    (* anyseq *)   reg        any_start, any_clear;
    (* anyseq *)   reg [31:0] noise_base;
    (* anyseq *)   reg [15:0] noise_total;
    (* anyseq *)   reg        awready, wready, bvalid;
    (* anyseq *)   reg [1:0]  bresp;
    (* anyseq *)   reg [63:0] noise_word;
    // Arbitrary but fixed result store, indexed by dense result number.
    (* anyconst *) reg [64*MAX_RESULTS-1:0] store;

    reg resetn = 1'b0;
    always @(posedge clk) resetn <= 1'b1;

    reg started = 1'b0;                  // start was sampled on an earlier clock
    wire start = resetn && !started && any_start;
    wire clear = resetn && !started && any_clear;
    always @(posedge clk) if (start) started <= 1'b1;

    // The descriptor is meaningful only on the start clock.
    wire [31:0] base_addr     = start ? cmd_base  : noise_base;
    wire [15:0] total_results = start ? cmd_total : noise_total;

    wire [16:0] total_beats = ({1'b0,cmd_total} + 17'd1) >> 1;
    wire [32:0] span_end = {1'b0,cmd_base} + {12'd0,total_beats,4'd0};

    always @* begin
        assume (cmd_base[3:0] == 4'd0);
        assume (span_end <= 33'h0_8000_0000);
        assume (cmd_total >= 16'd1 && cmd_total <= MAX_RESULTS);
        assume (cmd_batch >= 4'd1 && cmd_batch <= 4'd8);
    end

    // ------------------------------------------------------------------ DUT
    wire         done, error, rd_en;
    wire [31:0]  bytes_written, responses;
    wire [11:0]  rd_row;
    wire [2:0]   rd_token;
    reg  [63:0]  rd_data = 64'd0;
    wire [31:0]  awaddr;
    wire [7:0]   awlen;
    wire         awvalid, wvalid, wlast, bready;
    wire [127:0] wdata;
    wire [15:0]  wstrb;

    pfl_result_dma dut (
        .clk(clk), .resetn(resetn), .clear(clear), .start(start),
        .base_addr(base_addr), .total_results(total_results), .batch(cmd_batch),
        .done(done), .error(error), .bytes_written(bytes_written), .responses(responses),
        .rd_en(rd_en), .rd_row(rd_row), .rd_token(rd_token), .rd_data(rd_data),
        .m_axi_awaddr(awaddr), .m_axi_awlen(awlen), .m_axi_awvalid(awvalid),
        .m_axi_awready(awready), .m_axi_wdata(wdata), .m_axi_wstrb(wstrb),
        .m_axi_wlast(wlast), .m_axi_wvalid(wvalid), .m_axi_wready(wready),
        .m_axi_bresp(bresp), .m_axi_bvalid(bvalid), .m_axi_bready(bready)
    );

    wire aw_fire = awvalid && awready;
    wire w_fire  = wvalid && wready;
    wire b_fire  = bvalid && bready;

    // ---------------------------------------------------- result store model
    // Registered read: data follows rd_en by one clock, then holds.
    // Narrow shift-and-add index keeps the SAT problem small; A_rd_range
    // separately requires rd_row < 64, so no upper row bits are ignored.
    wire [9:0] row_w = {4'd0,rd_row[5:0]};
    wire [9:0] rd_index = (cmd_batch[0] ? row_w : 10'd0) +
                          (cmd_batch[1] ? row_w << 1 : 10'd0) +
                          (cmd_batch[2] ? row_w << 2 : 10'd0) +
                          (cmd_batch[3] ? row_w << 3 : 10'd0) + {7'd0,rd_token};

    // AND-OR selection of one stored word (zero when out of range).
    reg [63:0] rd_word, exp_lo, exp_hi;
    reg [16:0] beats = 0;         // accepted W beats, all bursts
    integer k;
    always @* begin
        rd_word = 0; exp_lo = 0; exp_hi = 0;
        for (k = 0; k < MAX_RESULTS; k = k + 1) begin
            rd_word = rd_word | ({64{rd_index == k}} & store[64*k +: 64]);
            exp_lo  = exp_lo  | ({64{{beats,1'b0} == k}} & store[64*k +: 64]);
            exp_hi  = exp_hi  | ({64{{beats,1'b1} == k}} & store[64*k +: 64]);
        end
    end

    reg [15:0] reads = 0;
    always @(posedge clk) if (resetn && rd_en) begin
        rd_data <= rd_index < MAX_RESULTS ? rd_word : noise_word;
        reads <= reads + 1'b1;
    end

    // ------------------------------------------------------------ scoreboard
    reg [16:0] burst_first = 0;   // dense beat number at start of current burst
    reg        aw_got = 0;       // current burst AW accepted
    reg        wl_got = 0;        // current burst final W accepted
    reg        w_seen = 0;        // current burst has offered W
    reg [3:0]  aw_age = 0;        // clocks since current burst's AW first offered
    reg [31:0] exp_bytes = 0, exp_resp = 0;
    reg        finished = 0;      // terminal B accepted
    reg        fin_error = 0;
    reg        w_before_aw = 0;   // history, for cover
    reg        aw_stalled = 0, w_stalled = 0;

    // Burst the specification requires at this point.
    wire [16:0] beats_remaining = total_beats - burst_first;
    wire [31:0] exp_addr = cmd_base + {11'd0,burst_first,4'd0};
    wire [16:0] page_room = 17'd256 - {9'd0,exp_addr[11:4]};
    wire [16:0] cap = page_room < 17'd16 ? page_room : 17'd16;
    wire [16:0] exp_len = beats_remaining < cap ? beats_remaining : cap;

    wire [16:0] burst_end = burst_first + exp_len;
    wire        last_burst = burst_end == total_beats;
    wire        terminal_b = b_fire && (bresp != 2'b00 || last_burst);
    wire        odd_tail = cmd_total[0] && beats == total_beats - 1'b1;

    integer i;
    reg [4:0] strobes;
    always @* begin
        strobes = 0;
        for (i = 0; i < 16; i = i + 1) strobes = strobes + wstrb[i];
    end

    always @(posedge clk) if (resetn) begin
        if (aw_fire) aw_got <= 1'b1;
        if (w_fire) begin
            beats <= beats + 1'b1;
            exp_bytes <= exp_bytes + strobes;
            if (wlast) wl_got <= 1'b1;
            if (!aw_got && !aw_fire) w_before_aw <= 1'b1;
        end
        if (wvalid) w_seen <= 1'b1;
        if ((awvalid || aw_got) && aw_age != 4'hf) aw_age <= aw_age + 1'b1;
        if (awvalid && !awready) aw_stalled <= 1'b1;
        if (wvalid && !wready) w_stalled <= 1'b1;
        if (b_fire) begin
            exp_resp <= exp_resp + 1'b1;
            aw_got <= 1'b0;
            wl_got <= 1'b0;
            w_seen <= 1'b0;
            aw_age <= 0;
            burst_first <= burst_end;
        end
        if (terminal_b) begin
            finished <= 1'b1;
            fin_error <= bresp != 2'b00;
        end
    end

    // ------------------------------------------------- AXI slave assumptions
    reg past_valid = 0;
    always @(posedge clk) past_valid <= 1'b1;

    always @(posedge clk) begin
        if (!resetn) assume (!bvalid);
        else begin
            if (bvalid) assume (aw_got && wl_got);
            if (past_valid && $past(resetn && bvalid && !bready)) begin
                assume (bvalid);
                assume (bresp == $past(bresp));
            end
        end
    end

    // ------------------------------------------------------------ assertions
    always @(posedge clk) begin
        if (!resetn) begin
            A_reset_quiet: assert (!awvalid && !wvalid && !bready);
        end else begin
            // Quiet before the command and after its terminal response.
            if (!started || finished) begin
                A_quiet: assert (!awvalid && !wvalid && !bready && !rd_en);
            end

            // AW: address sequence, alignment, length, 4 KiB containment.
            if (awvalid) begin
                A_aw_align: assert (awaddr[3:0] == 4'd0);
                A_aw_addr: assert (awaddr == exp_addr);
                A_aw_len: assert ({9'd0,awlen} + 17'd1 == exp_len);
                A_aw_max16: assert (awlen <= 8'd15);
                A_aw_4k: assert ({1'b0,awaddr[11:0]} + (({5'd0,awlen} + 13'd1) << 4) <= 13'd4096);
                A_aw_one: assert (!aw_got);          // one AW per burst / outstanding
            end

            // W: beat count, WLAST position, strobes, data order.
            if (wvalid) begin
                A_w_count: assert (!wl_got && beats < burst_end);
                A_w_last: assert (wlast == (beats + 1'b1 == burst_end));
                A_w_strb: assert (wstrb == (odd_tail ? 16'h00ff : 16'hffff));
                A_w_lo: assert (wdata[63:0] == exp_lo);
                if (odd_tail) begin
                    A_w_tail_zero: assert (wdata[127:64] == 64'd0);
                end else begin
                    A_w_hi: assert (wdata[127:64] == exp_hi);
                end
                // AW is offered (or done) whenever W is: never waits for WREADY.
                A_aw_not_after_w: assert (awvalid || aw_got);
            end
            // W is offered within 3 clocks of AW whatever AWREADY does.
            if (started && !finished && aw_age >= 4'd3) begin
                A_w_not_after_aw: assert (wvalid || w_seen);
            end

            // Result reads: dense order, in range.
            if (rd_en) begin
                A_rd_range: assert ({1'b0,rd_token} < cmd_batch && reads < cmd_total &&
                                    rd_row[11:6] == 6'd0);
                A_rd_order: assert ({6'd0,rd_index} == reads);
            end

            // B accepted only once the burst's AW and all W are through.
            if (bready) begin
                A_b_after_data: assert (aw_got && wl_got && beats == burst_end);
            end

            // Accounting.
            A_bytes: assert (bytes_written == exp_bytes);
            A_resp: assert (responses == exp_resp);

            // Stalled channels hold VALID and payload.
            if (past_valid && $past(resetn && awvalid && !awready)) begin
                A_aw_stable: assert (awvalid && $stable(awaddr) && $stable(awlen));
            end
            if (past_valid && $past(resetn && wvalid && !wready)) begin
                A_w_stable: assert (wvalid && $stable(wdata) && $stable(wstrb) && $stable(wlast));
            end

            // done: exactly one clock after the terminal B, and only then.
            if (past_valid) begin
                A_done_iff: assert (done == $past(resetn && terminal_b));
            end
            A_error: assert (error == (finished && fin_error));
            if (finished && !fin_error) begin
                A_total_bytes: assert (bytes_written == {13'd0,cmd_total,3'd0});
                A_total_beats: assert (beats == total_beats);
            end
        end
    end

    // ---------------------------------------------------------------- covers
    // Each condition is a SystemVerilog cover (SBY) and also a sticky seen_*
    // flag so that the built-in Yosys sat pass can search for it.
    wire hit_done_ok = resetn && done && !error;
    wire hit_split_odd = hit_done_ok && responses == 32'd2 &&
                         cmd_total == MAX_RESULTS && cmd_total[0] && cmd_base[11:4] == 8'hff;
    wire hit_err_w_before_aw = resetn && done && error && w_before_aw;
    wire hit_err_early = resetn && done && error && beats < total_beats;
    wire hit_stalls = hit_done_ok && aw_stalled && w_stalled && responses == 32'd2;

    (* keep *) reg seen_done_ok = 0, seen_split_odd = 0, seen_err_w_before_aw = 0;
    (* keep *) reg seen_err_early = 0, seen_stalls = 0;
    always @(posedge clk) begin
        if (hit_done_ok) seen_done_ok <= 1'b1;
        if (hit_split_odd) seen_split_odd <= 1'b1;
        if (hit_err_w_before_aw) seen_err_w_before_aw <= 1'b1;
        if (hit_err_early) seen_err_early <= 1'b1;
        if (hit_stalls) seen_stalls <= 1'b1;
    end

    always @(posedge clk) begin
        C_done_ok: cover (hit_done_ok);
        C_split_odd_done: cover (hit_split_odd);
        C_error_w_before_aw: cover (hit_err_w_before_aw);
        C_error_stops_early: cover (hit_err_early);
        C_stalls_done: cover (hit_stalls);
    end
endmodule
`default_nettype wire
