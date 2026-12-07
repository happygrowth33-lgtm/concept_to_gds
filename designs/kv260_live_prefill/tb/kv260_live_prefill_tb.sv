`timescale 1ns/1ps
module kv260_live_prefill_tb #(parameter ROWS=3);
    localparam integer BATCH=8, LENGTH=688*BATCH+16*((680*ROWS+15)/16), N=LENGTH/16;
    localparam [31:0] BASE=32'h1ff0;
    reg clk=0, resetn=0;
    always #4 clk=!clk;
    reg [18:0] s_axi_awaddr=0, s_axi_araddr=0;
    reg [2:0] s_axi_awprot=0, s_axi_arprot=0;
    reg s_axi_awvalid=0, s_axi_wvalid=0, s_axi_bready=0, s_axi_arvalid=0, s_axi_rready=0;
    reg [31:0] s_axi_wdata=0;
    reg [3:0] s_axi_wstrb=0;
    wire s_axi_awready,s_axi_wready,s_axi_bvalid,s_axi_arready,s_axi_rvalid;
    wire [31:0] s_axi_rdata;
    wire [1:0] s_axi_bresp,s_axi_rresp;
    wire m_axi_arvalid,m_axi_rready,m_axi_arlock,m_axi_aruser;
    wire [31:0] m_axi_araddr;
    wire [7:0] m_axi_arlen;
    wire [2:0] m_axi_arsize,m_axi_arprot;
    wire [1:0] m_axi_arburst;
    wire [3:0] m_axi_arcache,m_axi_arqos;
    reg m_axi_arready=0,m_axi_rvalid=0,m_axi_rlast=0;
    reg [127:0] m_axi_rdata=0;
    reg [1:0] m_axi_rresp=0;
    wire [31:0] m_axi_awaddr;
    wire [7:0] m_axi_awlen;
    wire [2:0] m_axi_awsize,m_axi_awprot;
    wire [1:0] m_axi_awburst;
    wire [3:0] m_axi_awcache,m_axi_awqos;
    wire m_axi_awlock,m_axi_awvalid,m_axi_wvalid,m_axi_wlast,m_axi_bready;
    wire [127:0] m_axi_wdata;
    wire [15:0] m_axi_wstrb;
    wire m_axi_awready=0, m_axi_wready=0, m_axi_bvalid=0;
    wire [1:0] m_axi_bresp=0;
    kv260_live_prefill dut(.*);
    always @(posedge clk)
        if (resetn && (m_axi_awvalid || m_axi_wvalid))
            $fatal(1,"MMIO-only command generated a DDR write");

    reg [127:0] memory[0:N-1];
    reg [63:0] oracle[0:ROWS*BATCH-1];
    // Independent, in-order AXI slave with a queue of accepted burst lengths.
    integer ar_q[0:N], pushed=0, popped=0, beat=0, ar_beats=0, returned=0;
    integer cycles=0, total_ar_stalls=0, total_r_idle=0;
    reg feed=0, inject_fault=0, hold_after_error=0, fault_seen=0;
    always @(posedge clk) begin
        cycles=cycles+1;
        if(resetn && m_axi_arvalid && !m_axi_arready) total_ar_stalls=total_ar_stalls+1;
        if(resetn && feed && popped<pushed && !m_axi_rvalid) total_r_idle=total_r_idle+1;
        if(resetn && m_axi_arvalid && m_axi_arready) begin
            if(m_axi_arsize!==4 || m_axi_arburst!==1 || m_axi_araddr!==BASE+16*ar_beats ||
               m_axi_araddr[11:0]+(m_axi_arlen+1)*16 > 4096 || ar_beats+m_axi_arlen+1>N)
                $fatal(1,"bad DDR AR address %x len %d",m_axi_araddr,m_axi_arlen);
            ar_q[pushed]=m_axi_arlen+1; pushed=pushed+1; ar_beats=ar_beats+m_axi_arlen+1;
        end
        if(resetn && m_axi_rvalid && m_axi_rready) begin
            if(m_axi_rresp!=0) fault_seen=1;
            returned=returned+1;
            if(m_axi_rlast) begin popped=popped+1; beat=0; end
            else beat=beat+1;
        end
    end
    integer seen_returned=0;
    always @(negedge clk) begin
        m_axi_arready=feed && (cycles%5!=2);
        // A held RVALID keeps every response signal stable until accepted.
        if(returned!=seen_returned || !feed) m_axi_rvalid=0;
        seen_returned=returned;
        if(!m_axi_rvalid && feed && popped<pushed && cycles%4!=1 && !(fault_seen && hold_after_error)) begin
            m_axi_rvalid=1; m_axi_rdata=memory[returned];
            m_axi_rlast=(beat+1==ar_q[popped]);
            m_axi_rresp=(inject_fault && returned==3) ? 2'b10 : 2'b00;
        end
    end

    task automatic aw(input [18:0] addr,input integer delay);
        repeat(delay+1) @(negedge clk);
        s_axi_awaddr=addr; s_axi_awvalid=1;
        do @(posedge clk); while(!s_axi_awready);
        @(negedge clk); s_axi_awvalid=0;
    endtask
    task automatic wd(input [31:0] data,input [3:0] strobe,input integer delay);
        repeat(delay+1) @(negedge clk);
        s_axi_wdata=data; s_axi_wstrb=strobe; s_axi_wvalid=1;
        do @(posedge clk); while(!s_axi_wready);
        @(negedge clk); s_axi_wvalid=0;
    endtask
    integer nw=0;
    task automatic wr(input [18:0] addr,input [31:0] data,input [1:0] resp,input [3:0] strobe=15);
        integer order;
        begin
            order=nw%3; nw=nw+1;
            fork aw(addr,order==0 ? 4 : 0); wd(data,strobe,order==1 ? 5 : 0); join
            do @(posedge clk); while(!s_axi_bvalid);
            repeat(3) begin
                if({s_axi_bvalid,s_axi_bresp} !== {1'b1,resp}) $fatal(1,"write %x data %x wanted resp %d got %d",addr,data,resp,s_axi_bresp);
                @(posedge clk);
            end
            @(negedge clk); s_axi_bready=1; @(negedge clk); s_axi_bready=0;
        end
    endtask
    task automatic read_word(input [18:0] addr,input [1:0] resp,output [31:0] value);
        begin
            @(negedge clk); s_axi_araddr=addr; s_axi_arvalid=1;
            do @(posedge clk); while(!s_axi_arready);
            @(negedge clk); s_axi_arvalid=0;
            do @(posedge clk); while(!s_axi_rvalid);
            value=s_axi_rdata;
            repeat(3) begin
                if({s_axi_rvalid,s_axi_rresp,s_axi_rdata} !== {1'b1,resp,value})
                    $fatal(1,"read %x expected resp %d observed %d", addr,resp,s_axi_rresp);
                @(posedge clk);
            end
            @(negedge clk); s_axi_rready=1; @(negedge clk); s_axi_rready=0;
        end
    endtask
    task automatic rd(input [18:0] addr,input [31:0] want);
        reg [31:0] got;
        begin read_word(addr,0,got); if(got!==want) $fatal(1,"read %x wanted %x, got %x",addr,want,got); end
    endtask
    task automatic arm(input bad);
        reg [31:0] ignored;
        begin
            if(popped!=pushed) $fatal(1,"recycling descriptor with AXI work outstanding");
            feed=0; inject_fault=bad; hold_after_error=bad; fault_seen=0;
            pushed=0; popped=0; beat=0; ar_beats=0; returned=0; seen_returned=0;
            wr(4,1,0); rd(8,1);
            wr(20,17,2); rd(20,ROWS); // Running descriptor is immutable.
            read_word(19'h40000,2,ignored);
            @(posedge clk); #1; feed=1;
        end
    endtask
    task automatic finish_job(input bad);
        reg [31:0] status;
        begin
            status=1;
            while(status==1) begin repeat(32) @(negedge clk); read_word(8,0,status); end
            if(status !== (bad ? 6 : 2) || popped!=pushed || ar_beats!=returned)
               $fatal(1,"invalid terminal status %x, bursts %d/%d, beats %d/%d",status,popped,pushed,returned,ar_beats);
            feed=0; @(negedge clk);
        end
    endtask
    task automatic check_results;
        integer i;
        reg [31:0] ticks,ignored;
        begin
            rd(8,2); read_word('h1c,0,ticks); if(!ticks) $fatal(1,"missing cycles");
            rd('h20,LENGTH); rd('h24,ROWS); rd('h28,BATCH*ROWS); rd('h2c,0);
            rd('h30,43*BATCH); rd('h34,N-43*BATCH);
            if(returned!=N) $fatal(1,"actual AXI R handshakes %d vs %d",returned,N);
            for(i=0;i<ROWS*BATCH;i=i+1) begin
                rd('h40000+i*8,oracle[i][31:0]); rd('h40004+i*8,oracle[i][63:32]);
            end
            read_word('h40000+ROWS*64,2,ignored);
            $display("PFL1 success rows=%0d tokens=%0d bytes=%0d activation_beats=%0d weight_beats=%0d exact_Q40=%0d cycles=%0d",ROWS,BATCH,LENGTH,43*BATCH,N-43*BATCH,ROWS*BATCH,ticks);
        end
    endtask

    string mempath,expectpath;
    reg [31:0] ignored;
    integer pending_at_error;
    initial begin
        if(!$value$plusargs("ddr=%s",mempath) || !$value$plusargs("q40=%s",expectpath)) $fatal(1,"need +ddr and +q40");
        $readmemh(mempath,memory); $readmemh(expectpath,oracle);
        repeat(5) @(negedge clk); resetn=1;
        rd(0,32'h50464c31); rd(8,0);
        wr('h1000c,BASE,2); // Detect accidental aliasing of upper Lite address bits.
        wr('h0c,BASE,0); wr('h10,LENGTH,0); wr('h14,ROWS,0); wr('h18,8,0);
        wr(4,1,2,7); wr('h0c,BASE+1,0); wr(4,1,2);
        wr('h0c,32'h7ffffff0,0); wr(4,1,2); wr('h0c,BASE,0);
        wr('h10,LENGTH+16,0); wr(4,1,2); wr('h10,LENGTH,0);
        wr('h18,9,0); wr(4,1,2); wr('h18,8,0);
        wr('h14,0,0); wr(4,1,2); wr('h14,4097,0); wr(4,1,2); wr('h14,ROWS,0);
        rd(8,0);
        if(m_axi_arvalid || ar_beats) $fatal(1,"invalid START emitted DDR transaction");
        arm(0); finish_job(0); check_results();
        arm(1);
        wait(fault_seen); @(negedge clk);
        pending_at_error=pushed-popped;
        if(pending_at_error<2) $fatal(1,"fault test needs multiple outstanding bursts");
        // Withhold all subsequent DDR responses. DONE must stay low while work remains.
        repeat(20) @(negedge clk); rd(8,1); hold_after_error=0;
        finish_job(1); read_word('h40000,2,ignored);
        arm(0); finish_job(0); check_results();
        if(total_ar_stalls==0 || total_r_idle==0) $fatal(1,"DDR stalls not exercised");
        $display("PASS PFL1 bad bounds, split/stalled Lite, fault drain (%0d bursts outstanding), restart, AR stalls=%0d R idle cycles=%0d",pending_at_error,total_ar_stalls,total_r_idle);
        $finish;
    end
    initial begin repeat(200000) @(posedge clk); $fatal(1,"PFL1 timeout q=%0d/%0d R=%0d",popped,pushed,returned); end
endmodule
