module coalescer_tb;
  logic clk=0,reset=1,wr_valid=0,drain=0,error_clear=0;
  logic [31:0] wr_addr;
  logic [127:0] wr_data;
  logic [23:0] probe_tag;
  wire wr_ready,empty,probe_block,error;
  wire m_axi_awvalid,m_axi_wvalid,m_axi_wlast,m_axi_bready;
  wire [31:0] m_axi_awaddr;
  wire [7:0] m_axi_awlen;
  wire [127:0] m_axi_wdata;
  logic m_axi_awready=0,m_axi_wready=0,m_axi_bvalid=0;
  logic [1:0] m_axi_bresp=0;
  gemma_write_coalescer dut(.*);
  always #5 clk=!clk;
  task tick; @(negedge clk); endtask
  task write(input logic [31:0] a,input logic [127:0] d);
    begin wr_valid=1;wr_addr=a;wr_data=d;#1;
      if (!wr_ready) $fatal(1,"write not accepted");
      tick;wr_valid=0;
    end
  endtask
  initial begin
    tick;reset=0;probe_tag='h1f;
    write('h1fe0,128'h12345678123456781234567812345678);
    write('h1ff0,128'haabbccddaabbccddaabbccddaabbccdd);
    #1; if (!probe_block) $fatal(1,"held-line hazard missing");
    wr_valid=1;wr_addr='h2000;wr_data='h42;#1;
    if (wr_ready) $fatal(1,"cross-page run incorrectly extended");
    tick;wr_valid=0;#1;
    if (!m_axi_awvalid || m_axi_awaddr!='h1fe0 || m_axi_awlen!=1) $fatal(1,"burst shape");
    // Deliberately hold AWREADY low until WVALID appears. WREADY is available.
    m_axi_wready=1;
    repeat (64) begin
      m_axi_awready=m_axi_wvalid;#1;
      if (!m_axi_awvalid || m_axi_awready || m_axi_wvalid || empty) $fatal(1,"observed different AW/W dependency");
      tick;
    end
    $display("OBSERVED 64 clocks AWVALID=1 WVALID=0 with AWREADY=WVALID and WREADY=1");
    m_axi_awready=1;tick;m_axi_awready=0;#1;
    if (!m_axi_wvalid || m_axi_wlast || m_axi_wdata!=128'h12345678123456781234567812345678) $fatal(1,"first W");
    tick;#1;
    if (!m_axi_wvalid || !m_axi_wlast || m_axi_wdata!=128'haabbccddaabbccddaabbccddaabbccdd) $fatal(1,"second W");
    tick; m_axi_bvalid=1;m_axi_bresp=2;#1;
    if (!m_axi_bready || empty) $fatal(1,"empty before error response");
    tick;m_axi_bvalid=0;#1;
    if (!empty || !error) $fatal(1,"sticky BRESP");
    error_clear=1;tick;error_clear=0;#1;
    if (error) $fatal(1,"error clear");
    write('h2000,128'h42);drain=1;tick;#1;
    if (!m_axi_awvalid || m_axi_awaddr!='h2000 || m_axi_awlen!=0) $fatal(1,"drained singleton");
    $display("PASS nominal issue, page boundary, held-line hazard, sticky BRESP, drain and AW/W dependency witness");
    $finish;
  end
endmodule
