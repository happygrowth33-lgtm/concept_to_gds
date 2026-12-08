// READ_LINES=1 instance for the proof.
module top(input wire clk, input wire reset, input wire line_allowed, line_flush, mem_valid, mem_write, rsp_ready,
           input wire [31:0] mem_addr, input wire [127:0] mem_wdata,
           input wire m_axi_arready, m_axi_rvalid, m_axi_rlast, m_axi_awready, m_axi_wready, m_axi_bvalid,
           input wire [127:0] m_axi_rdata, input wire [1:0] m_axi_rresp, m_axi_bresp);
    gemma_tensor_axi #(.READ_LINES(1)) dut(.*, .mem_ready(), .rsp_valid(), .rsp_error(), .rsp_data(),
        .m_axi_arvalid(), .m_axi_araddr(), .m_axi_arlen(), .m_axi_arsize(), .m_axi_arburst(), .m_axi_rready(),
        .m_axi_awvalid(), .m_axi_awaddr(), .m_axi_awlen(), .m_axi_awsize(), .m_axi_awburst(),
        .m_axi_wvalid(), .m_axi_wdata(), .m_axi_wstrb(), .m_axi_wlast(), .m_axi_bready());
endmodule
