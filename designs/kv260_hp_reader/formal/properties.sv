// Bounded formal protocol properties for kv_hp_reader and kv_hp_dual_reader.
module hp_transport_properties (
    input  wire         clk,
    input  wire         resetn,
    input  wire         start,
    input  wire [31:0]  base_addr,
    input  wire [31:0]  length_bytes,
    input  wire         stream_ready,
    input  wire         m_axi_arready,
    input  wire [127:0] m_axi_rdata,
    input  wire [1:0]   m_axi_rresp,
    input  wire         m_axi_rlast,
    input  wire         m_axi_rvalid,

    // CSR slave formal stimulus for kv_hp_dual_reader
    input  wire [5:0]   s_axi_awaddr,
    input  wire [31:0]  s_axi_wdata,
    input  wire [3:0]   s_axi_wstrb,
    input  wire         s_axi_awvalid,
    input  wire         s_axi_wvalid,
    input  wire         s_axi_bready,
    input  wire [5:0]   s_axi_araddr,
    input  wire         s_axi_arvalid,
    input  wire         s_axi_rready
);
    wire         busy, done, fault, stream_valid;
    wire [127:0] stream_data;
    wire [31:0]  m_axi_araddr;
    wire [7:0]   m_axi_arlen;
    wire [2:0]   m_axi_arsize;
    wire [1:0]   m_axi_arburst;
    wire         m_axi_arvalid, m_axi_rready;

    // Small parameterization (MAX_BURST_BEATS=4, MAX_OUTSTANDING=2, FIFO_DEPTH=8)
    // exercises multi-burst 4 KiB splitting, FIFO reservation saturation, and stalls within 14 clocks.
    kv_hp_reader #(
        .MAX_BURST_BEATS(4),
        .MAX_OUTSTANDING(2),
        .FIFO_DEPTH(8)
    ) dut_reader (
        .clk           (clk),
        .resetn        (resetn),
        .start         (start && !busy),
        .base_addr     (base_addr),
        .length_bytes  (length_bytes),
        .busy          (busy),
        .done          (done),
        .fault         (fault),
        .stream_valid  (stream_valid),
        .stream_data   (stream_data),
        .stream_ready  (stream_ready),
        .m_axi_araddr  (m_axi_araddr),
        .m_axi_arlen   (m_axi_arlen),
        .m_axi_arsize  (m_axi_arsize),
        .m_axi_arburst (m_axi_arburst),
        .m_axi_arvalid (m_axi_arvalid),
        .m_axi_arready (m_axi_arready),
        .m_axi_rdata   (m_axi_rdata),
        .m_axi_rresp   (m_axi_rresp),
        .m_axi_rlast   (m_axi_rlast),
        .m_axi_rvalid  (m_axi_rvalid),
        .m_axi_rready  (m_axi_rready)
    );

    wire        s_axi_awready, s_axi_wready, s_axi_bvalid, s_axi_arready, s_axi_rvalid;
    wire [1:0]  s_axi_bresp, s_axi_rresp;
    wire [31:0] s_axi_rdata;
    wire [31:0] hp0_araddr, hp1_araddr;
    wire [7:0]  hp0_arlen, hp1_arlen;
    wire        hp0_arvalid, hp1_arvalid;

    kv_hp_dual_reader #(
        .MAX_BURST_BEATS(4),
        .MAX_OUTSTANDING(2),
        .FIFO_DEPTH(8),
        .ENABLE_COMPUTE_PORT(1)
    ) dut_dual (
        .clk               (clk),
        .resetn            (resetn),
        .s_axi_awaddr      (s_axi_awaddr),
        .s_axi_awprot      (3'b000),
        .s_axi_awvalid     (s_axi_awvalid),
        .s_axi_awready     (s_axi_awready),
        .s_axi_wdata       (s_axi_wdata),
        .s_axi_wstrb       (s_axi_wstrb),
        .s_axi_wvalid      (s_axi_wvalid),
        .s_axi_wready      (s_axi_wready),
        .s_axi_bresp       (s_axi_bresp),
        .s_axi_bvalid      (s_axi_bvalid),
        .s_axi_bready      (s_axi_bready),
        .s_axi_araddr      (s_axi_araddr),
        .s_axi_arprot      (3'b000),
        .s_axi_arvalid     (s_axi_arvalid),
        .s_axi_arready     (s_axi_arready),
        .s_axi_rdata       (s_axi_rdata),
        .s_axi_rresp       (s_axi_rresp),
        .s_axi_rvalid      (s_axi_rvalid),
        .s_axi_rready      (s_axi_rready),
        .m_axi_hp0_araddr  (hp0_araddr),
        .m_axi_hp0_arlen   (hp0_arlen),
        .m_axi_hp0_arsize  (),
        .m_axi_hp0_arburst (),
        .m_axi_hp0_arprot  (),
        .m_axi_hp0_arcache (),
        .m_axi_hp0_arlock  (),
        .m_axi_hp0_aruser  (),
        .m_axi_hp0_arqos   (),
        .m_axi_hp0_arvalid (hp0_arvalid),
        .m_axi_hp0_arready (m_axi_arready),
        .m_axi_hp0_rdata   (128'd0),
        .m_axi_hp0_rresp   (m_axi_rresp),
        .m_axi_hp0_rlast   (m_axi_rlast),
        .m_axi_hp0_rvalid  (m_axi_rvalid),
        .m_axi_hp0_rready  (),
        .m_axi_hp1_araddr  (hp1_araddr),
        .m_axi_hp1_arlen   (hp1_arlen),
        .m_axi_hp1_arsize  (),
        .m_axi_hp1_arburst (),
        .m_axi_hp1_arprot  (),
        .m_axi_hp1_arcache (),
        .m_axi_hp1_arlock  (),
        .m_axi_hp1_aruser  (),
        .m_axi_hp1_arqos   (),
        .m_axi_hp1_arvalid (hp1_arvalid),
        .m_axi_hp1_arready (m_axi_arready),
        .m_axi_hp1_rdata   (128'd0),
        .m_axi_hp1_rresp   (m_axi_rresp),
        .m_axi_hp1_rlast   (m_axi_rlast),
        .m_axi_hp1_rvalid  (m_axi_rvalid),
        .m_axi_hp1_rready  (),
        .s0_valid          (),
        .s0_data           (),
        .s0_ready          (stream_ready),
        .s1_valid          (),
        .s1_data           (),
        .s1_ready          (stream_ready)
    );

    wire [32:0] last_beat_addr = {1'b0, m_axi_araddr} + ({25'd0, m_axi_arlen} << 4);

    reg past_valid = 1'b0;
    always @(posedge clk) begin
        past_valid <= 1'b1;
        if (!past_valid)
            assume(!resetn);

        if (!resetn) begin
            assert(!m_axi_arvalid);
            assert(!m_axi_rready);
            assert(!s_axi_awready && !s_axi_wready && !s_axi_arready);
            assert(!hp0_arvalid && !hp1_arvalid);
        end

        if (past_valid && resetn && $past(resetn)) begin
            // 1. AXI4 AR channel stall stability
            if ($past(m_axi_arvalid && !m_axi_arready)) begin
                assert(m_axi_arvalid);
                assert(m_axi_araddr  == $past(m_axi_araddr));
                assert(m_axi_arlen   == $past(m_axi_arlen));
                assert(m_axi_arsize  == $past(m_axi_arsize));
                assert(m_axi_arburst == $past(m_axi_arburst));
            end

            // 2. Every AR burst stays in DDR_LOW, 16B aligned, <= MAX_BURST_BEATS, and NEVER crosses 4 KiB
            if (m_axi_arvalid) begin
                assert(!m_axi_araddr[31]);
                assert(m_axi_araddr[3:0] == 4'b0000);
                assert(m_axi_arsize == 3'b100);
                assert(m_axi_arburst == 2'b01);
                assert(m_axi_arlen <= 8'd3);
                assert(last_beat_addr <= 33'h0_7fff_fff0);
                assert(last_beat_addr[31:12] == m_axi_araddr[31:12]);
            end

            // 3. Stream retention across backpressure (unless fault drain completed)
            if ($past(stream_valid && !stream_ready) && !(done && fault)) begin
                assert(stream_valid);
                assert(stream_data == $past(stream_data));
            end

            // 4. done is strictly a 1-cycle pulse and implies !busy
            if (done) begin
                assert(!busy);
                assert(!$past(done));
            end

            // 5. Dual wrapper AXI4-Lite B and R stability
            if ($past(s_axi_bvalid && !s_axi_bready)) begin
                assert(s_axi_bvalid);
                assert(s_axi_bresp == $past(s_axi_bresp));
            end
            if ($past(s_axi_rvalid && !s_axi_rready)) begin
                assert(s_axi_rvalid);
                assert({s_axi_rdata, s_axi_rresp} == $past({s_axi_rdata, s_axi_rresp}));
            end
        end
    end
endmodule
