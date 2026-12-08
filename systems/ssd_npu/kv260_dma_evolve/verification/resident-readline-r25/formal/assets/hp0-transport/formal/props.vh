// Independent properties for gemma_tensor_axi (READ_LINES=1). Included before
// `endmodule` of an otherwise unmodified copy of the RTL (see make_formal.sh).
//
// Environment model: one symbolic 16-byte word at address A with golden value
// `gold`. The AXI slave may stall, return any RRESP and any RLAST pattern, but a
// beat for address A with RRESP=OKAY carries `gold`. A write of A through this
// master updates `gold` at the W handshake. Memory may change behind the
// master's back only in a cycle with line_flush=1 (the contract of the caller).
`ifdef FORMAL
`ifndef FW
`define FW 128
`endif
    (* anyconst *) reg [31:0] f_A;
    (* anyseq *)   reg [`FW-1:0] f_newval;
    (* anyseq *)   reg f_foreign;                 // foreign writer changes A (only allowed with line_flush)
    reg [`FW-1:0] gold;
    reg f_init = 0;
    always @(posedge clk) f_init <= 1;
    always @(*) begin
        assume(f_A[3:0] == 0);
        if (!f_init) assume(reset);
    end

    // ---- environment bookkeeping (independent of the DUT's own counters)
    reg        e_rd;                               // a read burst is in flight (AR accepted, RLAST not yet seen)
    reg [31:0] e_addr;                             // address of the next beat
    reg [4:0]  e_beats;                            // beats seen in this burst (saturating)
    reg        e_len15;                            // the burst was issued with arlen=15
    reg        e_bad;                              // any RRESP!=0 or framing error so far in this burst
    reg        e_flush;                            // line_flush seen since the burst was issued
    wire ar_hs = m_axi_arvalid && m_axi_arready;
    wire r_hs  = m_axi_rvalid && m_axi_rready;
    wire aw_hs = m_axi_awvalid && m_axi_awready;
    wire w_hs  = m_axi_wvalid && m_axi_wready;
    wire b_hs  = m_axi_bvalid && m_axi_bready;
    wire [4:0] e_want = e_len15 ? 5'd16 : 5'd1;
    wire e_frame_ok = m_axi_rlast == (e_beats + 5'd1 == e_want);
    always @(*) if (r_hs && e_addr == f_A && m_axi_rresp == 0 && e_beats < e_want) assume(m_axi_rdata == gold);

    // ---- request bookkeeping
    wire accept = mem_valid && mem_ready;
    reg        q_rdA, q_any, q_write, q_flush, q_aligned;   // current request: read of A / flush since accept
    reg        q_line;                                       // request was issued as a 16-beat line fill
    reg [31:0] q_addr;
    always @(posedge clk) begin
        if (reset) begin
            e_rd <= 0; q_any <= 0; q_rdA <= 0;
        end else begin
            if (f_foreign && line_flush) gold <= f_newval;
            if (w_hs && m_axi_awaddr == f_A) gold <= m_axi_wdata;
            if (accept) begin
                q_any <= 1; q_write <= mem_write; q_addr <= mem_addr; q_aligned <= mem_addr[3:0] == 0;
                q_rdA <= !mem_write && mem_addr == f_A;
                q_flush <= 0;   // a flush in the accept cycle precedes the read, so the reply must still be current
            end else if (line_flush) q_flush <= 1;
            if (rsp_valid && rsp_ready) begin q_any <= 0; q_rdA <= 0; end
            if (ar_hs) begin
                e_rd <= 1; e_addr <= m_axi_araddr; e_beats <= 0; e_len15 <= m_axi_arlen == 15; e_bad <= 0;
                e_flush <= line_flush; q_line <= m_axi_arlen == 15;
            end else if (e_rd && line_flush) e_flush <= 1;
            if (r_hs) begin
                e_addr <= e_addr + 32'd16;
                if (e_beats != 5'd31) e_beats <= e_beats + 5'd1;
                if (m_axi_rresp != 0 || !e_frame_ok) e_bad <= 1;
                if (m_axi_rlast) e_rd <= 0;
            end
        end
    end

    reg f_past = 0;
    always @(posedge clk) f_past <= f_init && !reset;
    wire [3:0] a_idx = f_A[7:4];
    wire [23:0] a_tag = f_A[31:8];

    always @(posedge clk) if (f_past && !reset) begin
        // P1. AXI master and local response stability under stalls
        if ($past(m_axi_arvalid && !m_axi_arready)) begin
            assert(m_axi_arvalid); assert($stable(m_axi_araddr)); assert($stable(m_axi_arlen));
        end
        if ($past(m_axi_awvalid && !m_axi_awready)) begin assert(m_axi_awvalid); assert($stable(m_axi_awaddr)); end
        if ($past(m_axi_wvalid && !m_axi_wready)) begin assert(m_axi_wvalid); assert($stable(m_axi_wdata)); end
        if ($past(rsp_valid && !rsp_ready)) begin
            assert(rsp_valid); assert($stable(rsp_error)); assert($stable(rsp_data));
        end
        // one transaction at a time: no new AR/AW while a read burst or a write is open
        if (e_rd) begin assert(!m_axi_arvalid); assert(!m_axi_awvalid); assert(!m_axi_wvalid); end
    end

    always @(*) if (!reset) begin
        // P2. No 4 KiB crossing, legal burst shape
        if (m_axi_arvalid) begin
            assert(m_axi_araddr[3:0] == 0);
            assert(m_axi_arlen == 0 || m_axi_arlen == 15);
            if (m_axi_arlen == 15) assert(m_axi_araddr[7:0] == 0);
            assert({1'b0, m_axi_araddr[11:0]} + ({5'd0, m_axi_arlen} + 13'd1) * 13'd16 <= 13'd4096);
        end
        if (m_axi_awvalid) assert(m_axi_awaddr[3:0] == 0 && m_axi_awlen == 0);
        // P3. Tag uniqueness
        assert(!(valid[0] && valid[1] && tag0 == tag1));
        assert(!(hit0 && hit1));
    end

    // P4. Coherence invariants against the golden word
    always @(*) if (!reset && f_init) begin
        if (valid[0] && tag0 == a_tag) assert(lines.data[{1'b0, a_idx}] == gold);
        if (valid[1] && tag1 == a_tag) assert(lines.data[{1'b1, a_idx}] == gold);
        // a fill in progress that already stored beat A holds the golden value unless it can no longer validate
        if (state == R && filling && !cancelled && !fill_bad && !late_last && beat > a_idx &&
            (fill_slot ? tag1 : tag0) == a_tag)
            assert(lines.data[{fill_slot, a_idx}] == gold);
        // the reply itself
        if (rsp_valid && q_rdA && !rsp_error && !q_flush) assert(rsp_data == gold);
    end
    // auxiliary facts that make the above inductive
    always @(*) if (!reset && f_init) begin
        assert(state <= REPLY);
        assert(q_any == (state != IDLE));
        if (state != IDLE) assert(!q_rdA || (!q_write && q_addr == f_A));
        assert(e_rd == (state == R));
        if (state == AR || state == R) begin
            assert(!q_write && q_aligned);
            assert(!hit_reply);
            assert(m_axi_araddr == (filling ? {q_addr[31:8], 8'd0} : q_addr));
            if (filling) begin
                assert(wanted == q_addr[7:4]);
                assert((fill_slot ? tag1 : tag0) == q_addr[31:8]);
                assert(!valid[fill_slot]);
                assert(!(valid[!fill_slot] && tag0 == tag1));
                if (cancelled) assert(q_flush);   // companion fact for P3 (pointed out by AGY)
            end
        end
        if (state == AR && filling) begin assert(beat == 0 && !late_last && !fill_bad); end
        if (state == R) begin
            assert(e_len15 == filling);
            if (filling) begin
                assert(e_beats == (late_last ? e_beats : {1'b0, beat}));
                assert(late_last == (e_beats >= 5'd16));
                if (e_beats < 5'd16) assert(e_addr == {q_addr[31:8], 8'd0} + {e_beats, 4'd0});
                if (e_flush) assert(cancelled);
                if (!late_last && beat > wanted && q_rdA && !rsp_error && !q_flush) assert(reply_data == gold);
                assert(e_bad == (fill_bad || late_last));
                if (late_last) assert(rsp_error);
            end else begin
                if (e_beats == 0) assert(e_addr == q_addr);
                if (e_beats != 0) assert(rsp_error);
            end
        end
        if (state == REPLY && q_rdA && !rsp_error && !q_flush)
            assert((hit_reply ? lines.from_line : reply_data) == gold);
        if (state == AW_W || state == B) begin
            assert(q_write && q_aligned && m_axi_awaddr == q_addr);
            // the written line is not cached while the write is open
            if (tag0 == q_addr[31:8]) assert(!valid[0]);
            if (tag1 == q_addr[31:8]) assert(!valid[1]);
        end
    end

    // P5. Rejection of bad fills and bad single reads
    always @(posedge clk) if (f_past && !reset) begin
        // a line becomes valid only at the clean end of a 16-beat fill
        if ($rose(valid[0]) || $rose(valid[1]))
            assert($past(r_hs && m_axi_rlast && e_len15 && e_beats == 5'd15 && !e_bad && m_axi_rresp == 0 &&
                         !e_flush && !line_flush));
        // a burst with a framing error always ends in an error reply
        if ($past(r_hs && m_axi_rlast) && $past(!e_frame_ok || (e_bad && !e_len15))) assert(rsp_valid && rsp_error);
        // single-beat read: any RRESP!=0 is an error reply
        if ($past(r_hs && m_axi_rlast && !e_len15 && m_axi_rresp != 0)) assert(rsp_valid && rsp_error);
        // write: BRESP!=0 is an error reply
        if ($past(b_hs && m_axi_bresp != 0)) assert(rsp_valid && rsp_error);
        // unaligned request: error reply and no AXI activity
        if ($past(accept && mem_addr[3:0] != 0)) assert(rsp_valid && rsp_error);
    end
    // track RRESP on the wanted beat independently
    reg e_want_bad;
    always @(posedge clk) begin
        if (ar_hs) e_want_bad <= 0;
        if (r_hs && e_len15 && e_addr == q_addr && m_axi_rresp != 0 && e_beats < 5'd16) e_want_bad <= 1;
    end
    always @(posedge clk) if (f_past && !reset)
        if ($past(r_hs && m_axi_rlast && e_len15) && ($past(e_want_bad) || $past(e_addr == q_addr && m_axi_rresp != 0 && e_beats < 5'd16)))
            assert(rsp_valid && rsp_error);

    always @(*) if (!reset && f_init && state == R) begin
        if (filling && e_want_bad) assert(rsp_error);
        if (!filling && e_bad) assert(rsp_error);
    end

    // ---- reachability (non-vacuity)
    always @(posedge clk) if (f_past && !reset) begin
        cover(rsp_valid && hit_reply && q_rdA && !q_flush);                    // a hit served the golden word
        cover(valid == 2'b11);                                                 // both lines valid
        cover(rsp_valid && q_rdA && !rsp_error && !hit_reply && q_line);       // a fill served the golden word
        cover($fell(valid[0]) && $past(accept && mem_write));                  // a write invalidated a line
        cover(rsp_valid && rsp_error && q_line);                               // a rejected fill
    end
`endif
