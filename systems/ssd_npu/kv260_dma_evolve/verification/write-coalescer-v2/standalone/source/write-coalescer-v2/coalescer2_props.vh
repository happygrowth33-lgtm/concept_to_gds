// Golden-shadow proof for one symbolic byte: byte f_J of the 16-byte word at f_A.
//   expect : that byte after every write accepted on the local side (strobes applied)
//   memw   : that byte in the AXI subordinate (updated by W beats whose strobe covers it)
// The subordinate is free on every channel and may take W beats before, with or after AW.
// The address of a W beat is known to the checker from the module's burst base, checked
// against the AW address when AW is taken (C2).
    (* anyconst *) reg [31:0] f_A;
    (* anyconst *) reg [3:0] f_J;
    reg [7:0] expect, memw;
    reg f_init = 0;
    always @(posedge clk) f_init <= 1;
    always @(*) begin assume(f_A[3:0] == 0); if (!f_init) assume(reset); end

    wire acc = wr_valid && wr_ready;
    wire b_hs = m_axi_bvalid && m_axi_bready;
    reg [4:0] e_w;                    // W beats taken in the open burst (independent count)
    reg e_aw, e_last;                 // AW taken, last W beat taken
    reg [31:0] e_awaddr; reg [7:0] e_awlen;
    always @(posedge clk) begin
        if (reset) begin e_w <= 0; e_aw <= 0; e_last <= 0; memw <= expect; end
        else begin
            if (acc && wr_addr == f_A && wr_strb[f_J]) expect <= wr_data[8*f_J +: 8];
            if (aw_fire) begin e_aw <= 1; e_awaddr <= m_axi_awaddr; e_awlen <= m_axi_awlen; end
            if (w_fire) begin
                if (base + {23'd0, e_w, 4'd0} == f_A && m_axi_wstrb[f_J]) memw <= m_axi_wdata[8*f_J +: 8];
                e_w <= e_w + 5'd1;
                if (m_axi_wlast) e_last <= 1;
            end
            if (b_hs) begin e_w <= 0; e_aw <= 0; e_last <= 0; end
        end
    end
    always @(*) if (!(e_aw && e_last)) assume(!m_axi_bvalid);   // response only after AW and the last W beat

    wire [31:0] a_off = f_A - base;
    wire        a_in  = a_off < {23'd0, count, 4'd0};
    wire [3:0]  a_idx = a_off[7:4];
    wire [143:0] a_held = held[a_idx];
    wire [7:0]  a_byte = a_held[8*f_J +: 8];
    wire        a_strb = a_held[128 + f_J];
    reg f_past = 0;
    always @(posedge clk) f_past <= f_init && !reset;

    always @(*) if (f_init && !reset) begin
        // C1. Geometry
        assert(state <= B);
        assert(count <= 16 && sent <= count);
        if (count != 0) begin
            assert(base[3:0] == 0);
            assert({1'b0, base[11:0]} + {count, 4'd0} <= 13'd4096);
        end
        if (state != FILL) assert(count != 0);
        if (state == FILL) assert(sent == 0 || count != 0);
        if (m_axi_awvalid) begin
            assert(m_axi_awaddr[3:0] == 0 && m_axi_awlen <= 15);
            assert({1'b0, m_axi_awaddr[11:0]} + ({5'd0, m_axi_awlen} + 13'd1) * 13'd16 <= 13'd4096);
        end
        // C2. Framing seen by the subordinate
        assert(e_w == (state == FILL ? 5'd0 : sent));
        assert(e_aw == (state != FILL && (aw_done || state == B)));
        assert(e_last == (state != FILL && sent == count));
        if (state == B) assert(aw_done && sent == count);
        if (e_aw) assert(e_awaddr == base && e_awlen == {3'd0, count - 5'd1});
        if (m_axi_wvalid) assert(m_axi_wlast == (sent + 5'd1 == count));
        // C3. Independent channels: in SEND every outstanding valid is up, whatever the readies are
        if (state == SEND) begin
            assert(m_axi_awvalid == !aw_done);
            assert(m_axi_wvalid == (sent != count));
            assert(m_axi_awvalid || m_axi_wvalid);               // SEND never idles
        end else assert(!m_axi_awvalid && !m_axi_wvalid);
        // C4. Coherence with strobes
        if (!a_in) assert(memw == expect);
        else if (state == FILL || (state == SEND && {1'b0, a_idx} >= sent))
            assert((a_strb ? a_byte : memw) == expect);
        else assert(memw == expect);
        // C5. What the caller relies on
        if (empty) assert(memw == expect);
        if (!(state != FILL || (count != 0 && f_A[31:8] >= base[31:8] && f_A[31:8] <= last_addr[31:8])))
            assert(memw == expect);
        if (a_in) assert(probe_tag != f_A[31:8] || probe_block);
    end
    always @(posedge clk) if (f_past && !reset) begin
        // C6. Stability under stalls, each channel on its own
        if ($past(m_axi_awvalid && !m_axi_awready))
            assert(m_axi_awvalid && $stable(m_axi_awaddr) && $stable(m_axi_awlen));
        if ($past(m_axi_wvalid && !m_axi_wready))
            assert(m_axi_wvalid && $stable(m_axi_wdata) && $stable(m_axi_wstrb) && $stable(m_axi_wlast));
        // C7. Errors
        if ($past(b_hs && m_axi_bresp != 0)) assert(error);
        if ($past(error && !error_clear)) assert(error);
        // C8. Progress steps that do not depend on the other channel
        if ($past(state == FILL && count != 0 && drain && !acc)) assert(state == SEND);
        if ($past(state == SEND && m_axi_wvalid && m_axi_wready && !m_axi_awready && !aw_done))
            assert(sent == $past(sent) + 5'd1 && !aw_done);     // W advances with AW still waiting
        if ($past(state == SEND && m_axi_awvalid && m_axi_awready && !m_axi_wready))
            assert(aw_done && sent == $past(sent));             // AW completes with W still waiting
        // reachability
        cover(state == B && $past(state == SEND) && $past(!aw_done) && $past(count == 3));   // all W beats before AW
        cover(state == SEND && aw_done && sent == 0 && count == 2);                         // AW before any W
        cover(empty && $past(state == B) && $past(count == 16));
    end
