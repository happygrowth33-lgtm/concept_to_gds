`timescale 1ns/1ps
module kv260_q8_burst_tb;
    reg clk = 0, resetn = 0;
    always #5 clk = !clk;

    reg [5:0] s_axi_awaddr = 0, s_axi_araddr = 0;
    reg s_axi_awvalid = 0, s_axi_wvalid = 0, s_axi_arvalid = 0;
    reg s_axi_bready = 0, s_axi_rready = 0;
    reg [31:0] s_axi_wdata = 0;
    reg [3:0] s_axi_wstrb = 0;
    wire s_axi_awready, s_axi_wready, s_axi_bvalid, s_axi_arready, s_axi_rvalid;
    wire [1:0] s_axi_bresp, s_axi_rresp;
    wire [31:0] s_axi_rdata;

    wire [31:0] m_axi_araddr;
    wire [7:0] m_axi_arlen;
    wire [2:0] m_axi_arsize;
    wire [1:0] m_axi_arburst;
    wire m_axi_arvalid, m_axi_rready;
    reg m_axi_arready = 0, m_axi_rvalid = 0, m_axi_rlast = 0;
    reg [1:0] m_axi_rresp = 0;
    reg [63:0] m_axi_rdata = 0;

    kv260_q8_burst dut (
        .clk(clk), .resetn(resetn), .s_axi_awprot(3'b000), .s_axi_arprot(3'b000),
        .s_axi_awaddr(s_axi_awaddr), .s_axi_awvalid(s_axi_awvalid), .s_axi_awready(s_axi_awready),
        .s_axi_wdata(s_axi_wdata), .s_axi_wstrb(s_axi_wstrb), .s_axi_wvalid(s_axi_wvalid), .s_axi_wready(s_axi_wready),
        .s_axi_bresp(s_axi_bresp), .s_axi_bvalid(s_axi_bvalid), .s_axi_bready(s_axi_bready),
        .s_axi_araddr(s_axi_araddr), .s_axi_arvalid(s_axi_arvalid), .s_axi_arready(s_axi_arready),
        .s_axi_rdata(s_axi_rdata), .s_axi_rresp(s_axi_rresp), .s_axi_rvalid(s_axi_rvalid), .s_axi_rready(s_axi_rready),
        .m_axi_araddr(m_axi_araddr), .m_axi_arlen(m_axi_arlen), .m_axi_arsize(m_axi_arsize),
        .m_axi_arburst(m_axi_arburst), .m_axi_arvalid(m_axi_arvalid), .m_axi_arready(m_axi_arready),
        .m_axi_rdata(m_axi_rdata), .m_axi_rresp(m_axi_rresp), .m_axi_rlast(m_axi_rlast),
        .m_axi_rvalid(m_axi_rvalid), .m_axi_rready(m_axi_rready)
    );

    integer writes = 0, descriptors = 0, bursts = 0, stalled_ar = 0, beats_returned = 0;
    always @(posedge clk) if (resetn) begin
        if (m_axi_arvalid && m_axi_arready) bursts = bursts + 1;
        if (m_axi_arvalid && !m_axi_arready) stalled_ar = stalled_ar + 1;
        if (m_axi_rvalid && m_axi_rready) beats_returned = beats_returned + 1;
    end

    task automatic aw(input [5:0] addr, input integer delay);
        repeat (delay+1) @(negedge clk);
        s_axi_awaddr = addr; s_axi_awvalid = 1;
        do @(posedge clk); while (!s_axi_awready);
        @(negedge clk); s_axi_awvalid = 0;
    endtask

    task automatic wd(input [31:0] data, input [3:0] strobe, input integer delay);
        repeat (delay+1) @(negedge clk);
        s_axi_wdata = data; s_axi_wstrb = strobe; s_axi_wvalid = 1;
        do @(posedge clk); while (!s_axi_wready);
        @(negedge clk); s_axi_wvalid = 0;
    endtask

    // Exercise AW first, W first and simultaneous presentation.
    task automatic wr(input [5:0] addr, input [31:0] data, input [3:0] strobe, input [1:0] response);
        integer order;
        begin
            order = writes % 3;
            writes = writes + 1;
            fork
                aw(addr, order == 1 ? 4 : 0);
                wd(data, strobe, order == 0 ? 4 : 0);
            join
            do @(posedge clk); while (!s_axi_bvalid);
            repeat (3) begin
                if ({s_axi_bvalid,s_axi_bresp} !== {1'b1,response})
                    $fatal(1, "BR-1 write addr=%h expected resp=%d got %d", addr,response,s_axi_bresp);
                @(posedge clk);
            end
            @(negedge clk); s_axi_bready = 1;
            @(negedge clk); s_axi_bready = 0;
        end
    endtask

    task automatic rd(input [5:0] addr, input [31:0] expected, input [1:0] resp);
        reg [31:0] sampled;
        begin
            @(negedge clk); s_axi_araddr = addr; s_axi_arvalid = 1;
            do @(posedge clk); while (!s_axi_arready);
            @(negedge clk); s_axi_arvalid = 0;
            do @(posedge clk); while (!s_axi_rvalid);
            sampled = s_axi_rdata;
            repeat (3) begin
                if (s_axi_rvalid !== 1'b1 || s_axi_rresp !== resp || s_axi_rdata !== sampled ||
                    (resp == 0 && sampled !== expected))
                    $fatal(1, "BR-1/2 read addr=%h expected=%h/%d got=%h/%d",addr,expected,resp,sampled,s_axi_rresp);
                @(posedge clk);
            end
            @(negedge clk); s_axi_rready = 1;
            @(negedge clk); s_axi_rready = 0;
        end
    endtask

    task automatic accept_ar(input [31:0] addr);
        begin
            do @(posedge clk); while (!m_axi_arvalid);
            repeat (5) begin
                if ({m_axi_arvalid,m_axi_araddr,m_axi_arlen,m_axi_arsize,m_axi_arburst}
                    !== {1'b1,addr,8'd7,3'd3,2'b01})
                    $fatal(1, "BR-3/4 stalled AR fields at base %h",addr);
                @(posedge clk);
            end
            @(negedge clk); m_axi_arready = 1;
            @(negedge clk); m_axi_arready = 0;
        end
    endtask

    reg [63:0] beats[0:7];
    task automatic beat(input integer index, input [1:0] resp, input last, input integer gap);
        begin
            // RDATA and RLAST during invalid cycles intentionally differ from legal payload.
            m_axi_rdata = 64'hbad1_bad2_bad3_bad4; m_axi_rlast = 1; m_axi_rresp = 2'b10;
            repeat (gap+1) @(negedge clk);
            m_axi_rdata = beats[index % 8]; m_axi_rlast = last; m_axi_rresp = resp; m_axi_rvalid = 1;
            do @(posedge clk); while (!m_axi_rready);
            @(negedge clk); m_axi_rvalid = 0;
        end
    endtask

    integer successes = 0;
    // mode 0 valid, 1 RRESP fault, 2 early RLAST, 3 late RLAST.
    task automatic run_block(input [31:0] base, input integer dot, input integer mode, input check_busy);
        integer n, total;
        begin
            wr(4,base,15,0); wr(0,1,15,0);
            descriptors = descriptors + 1;
            if (check_busy) begin
                rd(0,1,0); rd(8,0,0);
                wr(0,1,15,2); wr(4,32'h100,15,2); rd(4,base,0);
            end
            accept_ar(base);
            total = mode == 2 ? 3 : mode == 3 ? 10 : 8;
            for (n=0; n<total; n=n+1) begin
                beat(n,mode == 1 && n == 2 ? 2'b10 : 2'b00,n == total-1,(descriptors+n)%3);
                if (mode == 3 && n == 7) rd(0,1,0);
            end
            repeat (10) @(negedge clk);
            if (mode == 0) successes = successes + 1;
            rd(0,mode == 0 ? 2 : 6,0); rd(8,mode == 0 ? dot : 0,0); rd(12,successes,0);
        end
    endtask

    reg [1023:0] path;
    integer f, got, expected, j, examples = 0;
    initial begin
        if (!$value$plusargs("vectors=%s",path)) $fatal(1,"supply +vectors from model.py");
        f = $fopen(path,"r");
        if (!f) $fatal(1,"vector file unavailable");
        repeat (4) @(negedge clk); resetn=1;
        rd(0,0,0); rd(8,0,0); rd(12,0,0);
        wr(4,32'h40,15,0); wr(4,32'h80,7,2); rd(4,32'h40,0);
        wr(4,32'h42,15,0); wr(0,1,15,2);
        wr(4,32'h80000000,15,0); wr(0,1,15,2);
        wr(0,2,15,2); wr(8,1,15,2); rd(16,0,2);
        if (m_axi_arvalid !== 0) $fatal(1,"BR-3 rejected descriptor issued AR");
        while ($fscanf(f,"%d",expected) == 1) begin
            for (j=0; j<8; j=j+1) begin
                got = $fscanf(f,"%h", beats[j]);
                if (got != 1) $fatal(1,"incomplete model fixture");
            end
            run_block(examples == 0 ? 32'h7fffffc0 : 32'hfc0 + 64*examples,expected,0,examples == 0);
            examples = examples + 1;
        end
        if (examples != 67) $fatal(1,"unexpected model coverage %0d",examples);
        run_block(32'hfc0,0,1,0);
        run_block(32'hfc0,0,2,0);
        run_block(32'hfc0,0,3,0);
        run_block(32'hfc0,expected,0,0);
        if (bursts !== descriptors || beats_returned !== 8*descriptors - 5 + 2 || stalled_ar < descriptors)
            $fatal(1,"burst/beat accounting mismatch: AR=%0d, beats=%0d",bursts,beats_returned);
        // Reset mid-transfer. The DDR responder shares reset and discards its pending burst.
        wr(0,1,15,0); descriptors = descriptors + 1; accept_ar(32'hfc0);
        beat(0,0,0,0);
        @(negedge clk); resetn = 0;
        repeat (3) @(negedge clk); resetn = 1; successes = 0;
        rd(0,0,0); rd(8,0,0); rd(12,0,0);
        run_block(32'hfc0,expected,0,0);
        if (bursts != 73 || beats_returned != 574)
            $fatal(1,"reset recovery transaction accounting");
        $display("PASS BR-1..5: 69 successful signed dots, 3 response faults, 1 mid-burst reset; %0d bursts, %0d accepted beats, %0d stalled AR cycles",bursts,beats_returned,stalled_ar);
        $finish;
    end
    initial begin
        repeat (80000) @(posedge clk);
        $fatal(1,"AXI simulation deadlock");
    end
endmodule
