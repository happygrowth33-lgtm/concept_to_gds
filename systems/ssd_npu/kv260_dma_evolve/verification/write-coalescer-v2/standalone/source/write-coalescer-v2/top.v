module top(input wire clk, reset, wr_valid, drain, error_clear, m_axi_awready, m_axi_wready, m_axi_bvalid,
           input wire [31:0] wr_addr, input wire [127:0] wr_data, input wire [23:0] probe_tag, input wire [15:0] wr_strb,
           input wire [1:0] m_axi_bresp);
    gemma_write_coalescer2 dut(.*, .wr_ready(), .empty(), .probe_block(), .error(), .m_axi_awvalid(),
        .m_axi_awaddr(), .m_axi_awlen(), .m_axi_wvalid(), .m_axi_wdata(), .m_axi_wlast(), .m_axi_wstrb(), .m_axi_bready());
endmodule
