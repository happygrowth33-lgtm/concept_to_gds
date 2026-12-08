// Golden-shadow proof for one symbolic 16-byte word at address f_A.
//   expect : data of the last write to f_A accepted on the local side
//   memw   : what the AXI slave holds at f_A (updated at each W beat for that address)
// The environment tracks the beat address from AW independently of the module's counters.
    (* anyconst *) reg [31:0] f_A;
    reg [127:0] expect, memw;
    reg f_init = 0;
    always @(posedge clk) f_init <= 1;
    always @(*) begin assume(f_A[3:0] == 0); if (!f_init) assume(reset); end

    reg        e_open;                 // AW accepted, burst not finished
    reg [31:0] e_addr;                 // address of the next W beat
    reg [8:0]  e_left;                 // beats still expected
    reg        e_wait_b;
    wire aw_hs = m_axi_awvalid && m_axi_awready;
    wire w_hs  = m_axi_wvalid && m_axi_wready;
    wire b_hs  = m_axi_bvalid && m_axi_bready;
    wire acc   = wr_valid && wr_ready;
    always @(posedge clk) begin
        if (reset) begin e_open <= 0; e_wait_b <= 0; memw <= expect; end
        else begin
            if (acc && wr_addr == f_A) expect <= wr_data;
            if (aw_hs) begin e_open <= 1; e_addr <= m_axi_awaddr; e_left <= {1'b0, m_axi_awlen} + 9'd1; end
            if (w_hs) begin
                if (e_addr == f_A) memw <= m_axi_wdata;
                e_addr <= e_addr + 32'd16; e_left <= e_left - 9'd1;
                if (m_axi_wlast) begin e_open <= 0; e_wait_b <= 1; end
            end
            if (b_hs) e_wait_b <= 0;
        end
    end
    always @(*) if (!e_wait_b) assume(!m_axi_bvalid);       // slave answers only after the last W beat

    wire [31:0] a_off = f_A - base;
    wire        a_in  = a_off < {23'd0, count, 4'd0};      // offset form: no wrap at the top of the address space
    wire [3:0]  a_idx = a_off[7:4];
    reg f_past = 0;
    always @(posedge clk) f_past <= f_init && !reset;

    always @(*) if (f_init && !reset) begin
        // C1. Geometry
        assert(count <= 16 && sent <= count);
        if (count != 0) begin
            assert(base[3:0] == 0);
            assert({1'b0, base[11:0]} + {count, 4'd0} <= 13'd4096);          // run stays in one 4 KiB page
        end
        if (state != FILL) assert(count != 0);
        if (m_axi_awvalid) begin
            assert(m_axi_awaddr[3:0] == 0 && m_axi_awlen <= 15);
            assert({1'b0, m_axi_awaddr[11:0]} + ({5'd0, m_axi_awlen} + 13'd1) * 13'd16 <= 13'd4096);
        end
        // C2. Burst framing seen by the slave
        assert(e_open == (state == W));
        assert(e_wait_b == (state == B));
        if (state == W) begin
            assert(sent < count);
            assert(e_left == {4'd0, count - sent});
            assert(e_addr == base + {23'd0, sent, 4'd0});
            assert(m_axi_wlast == (e_left == 1));
        end
        if (state == B) assert(sent == count);
        if (state == AW) assert(sent == 0);
        // C3. Coherence: memory plus held words always reproduce the accepted order
        if (!a_in) assert(memw == expect);
        else if (state == FILL || state == AW) assert(held[a_idx] == expect);
        else if (state == W && {1'b0, a_idx} >= sent) assert(held[a_idx] == expect);
        else assert(memw == expect);
        // C4. What the caller relies on
        if (empty) assert(memw == expect);
        if (!(state != FILL || (count != 0 && f_A[31:8] >= base[31:8] && f_A[31:8] <= last_addr[31:8])))
            assert(memw == expect);                                           // a read let through sees current data
        if (a_in) assert(probe_tag != f_A[31:8] || probe_block);
    end
    always @(posedge clk) if (f_past && !reset) begin
        // C5. AXI stability under stalls
        if ($past(m_axi_awvalid && !m_axi_awready)) begin
            assert(m_axi_awvalid && $stable(m_axi_awaddr) && $stable(m_axi_awlen));
        end
        if ($past(m_axi_wvalid && !m_axi_wready)) begin
            assert(m_axi_wvalid && $stable(m_axi_wdata) && $stable(m_axi_wlast));
        end
        // C6. A failed burst is reported and stays reported
        if ($past(b_hs && m_axi_bresp != 0)) assert(error);
        if ($past(error && !error_clear)) assert(error);
        // C7. With drain held and nothing new accepted, the module never refuses to make progress
        if ($past(state == FILL && count != 0 && drain && !acc)) assert(state == AW);
        // reachability
        cover(empty && $past(state == B) && $past(count == 16));
        cover(empty && $past(state == B) && $past(count == 3) && memw == expect && $past(a_in));
        cover(state == AW && $past(wr_valid && !wr_ready && !drain));
    end
