`timescale 1ns/1ps
module gemma_decoder_kv260_tb #(parameter READ_LINES=1);
    reg clk=0,resetn=0;
    reg [15:0] s_axi_awaddr=0;
    reg [2:0] s_axi_awprot=0;
    reg  s_axi_awvalid=0;
    wire  s_axi_awready;
    reg [31:0] s_axi_wdata=0;
    reg [3:0] s_axi_wstrb=0;
    reg  s_axi_wvalid=0;
    wire  s_axi_wready;
    wire [1:0] s_axi_bresp;
    wire  s_axi_bvalid;
    reg  s_axi_bready=0;
    reg [15:0] s_axi_araddr=0;
    reg [2:0] s_axi_arprot=0;
    reg  s_axi_arvalid=0;
    wire  s_axi_arready;
    wire [31:0] s_axi_rdata;
    wire [1:0] s_axi_rresp;
    wire  s_axi_rvalid;
    reg  s_axi_rready=0;
    wire [127:0] m_axi_araddr;
    wire [31:0] m_axi_arlen;
    wire [11:0] m_axi_arsize;
    wire [7:0] m_axi_arburst;
    wire [3:0] m_axi_arvalid;
    wire [3:0] m_axi_rready;
    reg [3:0] m_axi_arready=0;
    reg [3:0] m_axi_rvalid=0;
    reg [511:0] m_axi_rdata=0;
    reg [7:0] m_axi_rresp=0;
    reg [3:0] m_axi_rlast=0;
    wire [127:0] m_axi_awaddr;
    wire [31:0] m_axi_awlen;
    wire [11:0] m_axi_awsize;
    wire [7:0] m_axi_awburst;
    wire [3:0] m_axi_awvalid;
    wire [511:0] m_axi_wdata;
    wire [63:0] m_axi_wstrb;
    wire [3:0] m_axi_wlast;
    wire [3:0] m_axi_wvalid;
    wire [3:0] m_axi_bready;
    reg [3:0] m_axi_awready=0;
    reg [3:0] m_axi_wready=0;
    reg [3:0] m_axi_bvalid=0;
    reg [7:0] m_axi_bresp=0;
    always #4 clk=!clk;
    gemma_decoder_kv260 #(.READ_LINES(READ_LINES)) dut(.*);
    reg saw_ar=0;
    integer writes=0;
    always @(posedge clk) if(resetn) begin
        if (|(m_axi_arvalid&m_axi_arready)) begin
            if(saw_ar || m_axi_arvalid!==4'b0001 || m_axi_araddr[31:0] !== (READ_LINES ? 32'h10000500 : 32'h10000550) ||
               m_axi_arsize[2:0]!==4 || m_axi_arlen[7:0] !== (READ_LINES ? 15 : 0))
                $fatal(1,"unexpected integrated memory command %b %h",m_axi_arvalid,m_axi_araddr);
            saw_ar<=1;
        end
        if (|(m_axi_awvalid&m_axi_awready)) writes<=writes+1;
    end
    task automatic write_cfg(input [15:0] addr,input [31:0] data,input [1:0] response);
        begin
            @(negedge clk);s_axi_awaddr=addr;s_axi_awvalid=1;
            do @(posedge clk);while(!s_axi_awready);
            @(negedge clk);s_axi_awvalid=0;
            repeat (2) @(negedge clk);
            s_axi_wdata=data;s_axi_wstrb=15;s_axi_wvalid=1;
            do @(posedge clk);while(!s_axi_wready);
            @(negedge clk);s_axi_wvalid=0;
            do @(negedge clk);while(!s_axi_bvalid);
            if(s_axi_bresp!==response) $fatal(1,"write %h expected %d got %d",addr,response,s_axi_bresp);
            s_axi_bready=1;
            @(negedge clk);s_axi_bready=0;
        end
    endtask
    task automatic read_cfg(input [15:0] addr,output [31:0] value);
        begin
            @(negedge clk);s_axi_araddr=addr;s_axi_arvalid=1;
            do @(posedge clk);while(!s_axi_arready);
            @(negedge clk);s_axi_arvalid=0;
            do @(negedge clk);while(!s_axi_rvalid);
            value=s_axi_rdata;
            if(s_axi_rresp!=0) $fatal(1,"unexpected CSR read response");
            s_axi_rready=1;
            @(negedge clk);s_axi_rready=0;
        end
    endtask
    task automatic check_cfg(input [15:0] addr,input [31:0] expected);
        reg [31:0] got;
        begin read_cfg(addr,got);if(got!==expected) $fatal(1,"read %h expected %h got %h",addr,expected,got);end
    endtask
    task automatic wait_done(input [31:0] expected);
        reg [31:0] status;
        begin
            status=1;
            while(status[0]) read_cfg(8,status);
            if(status!==expected) $fatal(1,"expected terminal status %h got %h",expected,status);
        end
    endtask
    task automatic ddr_fault;
        begin
            @(negedge clk);m_axi_rvalid=1;m_axi_rresp=2;m_axi_rlast=0;
            do @(posedge clk);while(!m_axi_rready[0]);
            @(negedge clk);m_axi_rvalid=0;
            check_cfg('h7c,0);
            check_cfg(8,1);
            write_cfg('h2c,32'h20001000,2);
            if (READ_LINES) begin
                // The embedding requests beat 5. Inject its RRESP error and drain.
                for (integer n=1;n<15;n=n+1) begin
                    @(negedge clk);m_axi_rvalid=1;m_axi_rresp=(n==5 ? 2 : 0);
                    do @(posedge clk);while(!m_axi_rready[0]);
                end
            end
            @(negedge clk);m_axi_rvalid=1;m_axi_rresp=0;m_axi_rlast=1;
            do @(posedge clk);while(!m_axi_rready[0]);
            @(negedge clk);m_axi_rvalid=0;
        end
    endtask
    initial begin
        repeat(5) @(negedge clk); resetn=1;
        m_axi_arready=4'hf;m_axi_awready=4'hf;m_axi_wready=4'hf;
        check_cfg(0,32'h47444501);check_cfg('h58,2048);check_cfg('h68,32'h01080007);
        check_cfg('h6c,542);check_cfg('h70,545);check_cfg('h74,32'h00035ffe);
        check_cfg('h78,0);check_cfg('h7c,1);
        write_cfg('h74,32'hffffffff,2);
        write_cfg('h0c,1,0);
        write_cfg('h20,32'h01000000,0);write_cfg('h24,32'h09000000,0);
        write_cfg('h28,32'h10000000,0);write_cfg('h2c,32'h01000000,0);
        write_cfg('h30,32'h30000000,0);write_cfg('h34,32'h38000000,0);write_cfg('h38,32'h40000000,0);
        write_cfg(4,1,0);wait_done('h36); // bad argument, begin response and done
        check_cfg('h44,0);
        write_cfg('h0c,2,0);write_cfg('h2c,32'h20000000,0);
        write_cfg(4,1,0);wait_done('h12);
        check_cfg('h44,1);check_cfg('h48,1);check_cfg('h7c,3);
        write_cfg('h10,2,0);write_cfg('h14,0,0);
        write_cfg(4,2,0);wait(saw_ar);
        ddr_fault();
        wait_done('h46);check_cfg('h44,2);check_cfg('h48,2);check_cfg('h7c,3);
        if(writes) $fatal(1,"failed embedding wrote DDR");
        write_cfg(4,2,0);wait_done('h26);
        write_cfg('h0c,3,0);write_cfg(4,1,0);wait_done('h12);
        $display("PASS GDE1 native capability/epoch, protected writes, DDR-fault drain, rejection and restart");
        $finish;
    end
    initial begin repeat(10000) @(posedge clk);$fatal(1,"GDE1 deadline");end
endmodule
