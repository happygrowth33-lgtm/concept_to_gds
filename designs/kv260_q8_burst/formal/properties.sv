// Check observable channel behavior independently of the internal state encoding.
module burst_properties(input clk, resetn,
    input [5:0] s_axi_awaddr, s_axi_araddr, input [31:0] s_axi_wdata,
    input [3:0] s_axi_wstrb,
    input s_axi_awvalid, s_axi_wvalid, s_axi_arvalid, s_axi_bready, s_axi_rready,
    input m_axi_arready, m_axi_rvalid, m_axi_rlast, input [1:0] m_axi_rresp);
    wire s_axi_bvalid, s_axi_rvalid, m_axi_arvalid, m_axi_rready;
    wire [1:0] s_axi_bresp, s_axi_rresp, m_axi_arburst;
    wire [31:0] s_axi_rdata, m_axi_araddr;
    wire [7:0] m_axi_arlen;
    wire [2:0] m_axi_arsize;
    wire s_axi_awready, s_axi_wready, s_axi_arready;
    wire [2:0] m_axi_arprot;
    wire [3:0] m_axi_arcache, m_axi_arqos;
    wire m_axi_arlock, m_axi_aruser;
    kv260_q8_burst dut(.m_axi_rdata(64'b0),.s_axi_awprot(3'b0),.s_axi_arprot(3'b0),.*);

    reg past_valid = 0;
    always @(posedge clk) begin
        past_valid <= 1;
        if (!past_valid) assume(!resetn);
        if (past_valid && resetn && $past(resetn)) begin
            if ($past(m_axi_arvalid && !m_axi_arready)) begin
                assert(m_axi_arvalid);
                assert(m_axi_araddr == $past(m_axi_araddr));
            end
            if ($past(s_axi_rvalid && !s_axi_rready)) begin
                assert(s_axi_rvalid);
                assert({s_axi_rdata,s_axi_rresp} == $past({s_axi_rdata,s_axi_rresp}));
            end
            if ($past(s_axi_bvalid && !s_axi_bready)) begin
                assert(s_axi_bvalid);
                assert(s_axi_bresp == $past(s_axi_bresp));
            end
            if (m_axi_arvalid) begin
                assert(!m_axi_araddr[31] && m_axi_araddr[5:0] == 0);
                assert(m_axi_arlen == 7 && m_axi_arsize == 3 && m_axi_arburst == 1);
                assert(!m_axi_rready);
            end
        end
    end
endmodule
