`timescale 1ns/1ps
// Two independent read-only DDR targets. Requests queue in issue order and
// each response beat remains stable through RREADY stalls. AR and R use
// independent deterministic stall schedules.
module bench_ddr #(parameter PORT = 0) (
    input wire clk, resetn, pause_reads,
    input wire [31:0] fault_addr,
    input wire [31:0] araddr, input wire [7:0] arlen,
    input wire [2:0] arsize, input wire [1:0] arburst,
    input wire arvalid, output wire arready,
    output reg [127:0] rdata, output reg [1:0] rresp,
    output reg rlast, rvalid, input wire rready
);
    reg [7:0] mem [0:16383];
    reg [31:0] rng;
    integer i;
    initial begin
        rng = 32'h78c31b57 + PORT;
        for (i=0; i<16384; i=i+1) begin
            rng = rng ^ (rng << 13);
            rng = rng ^ (rng >> 17);
            rng = rng ^ (rng << 5);
            mem[i] = rng[7:0];
        end
    end
    integer clock_no, issued, retired, word_index, ar_stalls;
    reg [31:0] heads [0:31];
    reg [7:0] lens [0:31];
    reg was_stalled;
    reg [44:0] stalled_ar;
    wire [31:0] next_addr = heads[retired%32] + word_index*16;
    assign arready = resetn && issued-retired < 32 && (clock_no+PORT)%5 < 2;
    always @(posedge clk) begin
        if (!resetn) begin
            clock_no<=0; issued<=0; retired<=0; word_index<=0; ar_stalls<=0;
            rvalid<=0; rlast<=0; rdata<=0; rresp<=0; was_stalled<=0;
        end else begin
            clock_no <= clock_no + 1;
            if (was_stalled && (!arvalid || {araddr,arlen,arsize,arburst} !== stalled_ar))
                $fatal(1,"AR payload changed during backpressure on port %0d",PORT);
            was_stalled <= arvalid && !arready;
            stalled_ar <= {araddr,arlen,arsize,arburst};
            if (arvalid && !arready) ar_stalls <= ar_stalls+1;
            if (arvalid && arready) begin
                if (arsize !== 4 || arburst !== 1 || araddr[3:0] !== 0 ||
                    araddr[11:0] + (arlen+1)*16 > 4096 ||
                    araddr + (arlen+1)*16 > 16384 || arlen >= 16)
                    $fatal(1,"invalid DDR burst port %0d at %h arlen=%d",PORT,araddr,arlen);
                heads[issued%32] <= araddr;
                lens[issued%32] <= arlen;
                issued <= issued + 1;
            end
            if (rvalid && rready) begin
                rvalid <= 0;
                if (rlast) begin
                    retired <= retired+1;
                    word_index <= 0;
                end else word_index <= word_index+1;
            end
            if (!rvalid && !pause_reads && retired != issued && (clock_no+PORT)%7 != 0) begin
                for (i=0; i<16; i=i+1)
                    rdata[8*i+:8] <= mem[next_addr+i];
                rresp <= (fault_addr == next_addr) ? 2'b10 : 2'b00;
                rlast <= word_index == lens[retired%32];
                rvalid <= 1;
            end
        end
    end
endmodule

module integrated_tb #(parameter ENABLE_ROW = 1'b1);
    reg clk = 0, resetn = 0;
    always #2.5 clk = ~clk;
    reg [11:0] s_axi_awaddr = 0, s_axi_araddr = 0;
    reg [2:0] s_axi_awprot = 0, s_axi_arprot = 0;
    reg [31:0] s_axi_wdata = 0;
    reg [3:0] s_axi_wstrb = 15;
    reg s_axi_awvalid = 0, s_axi_wvalid = 0, s_axi_bready = 0;
    reg s_axi_arvalid = 0, s_axi_rready = 0;
    wire s_axi_awready, s_axi_wready, s_axi_bvalid, s_axi_arready, s_axi_rvalid;
    wire [1:0] s_axi_bresp, s_axi_rresp;
    wire [31:0] s_axi_rdata;
    reg pause0=0, pause1=0;
    reg [31:0] bad0=32'hffffffff, bad1=32'hffffffff;
    wire [31:0] m0_axi_araddr;
    wire [7:0] m0_axi_arlen;
    wire [2:0] m0_axi_arsize, m0_axi_arprot;
    wire [1:0] m0_axi_arburst, m0_axi_rresp;
    wire [127:0] m0_axi_rdata;
    wire [3:0] m0_axi_arcache, m0_axi_arqos;
    wire m0_axi_arvalid, m0_axi_arready, m0_axi_rlast, m0_axi_rvalid, m0_axi_rready, m0_axi_aruser, m0_axi_arlock;
    bench_ddr #(.PORT(0)) ddr0 (.clk(clk), .resetn(resetn), .pause_reads(pause0), .fault_addr(bad0),
        .araddr(m0_axi_araddr), .arlen(m0_axi_arlen), .arsize(m0_axi_arsize),
        .arburst(m0_axi_arburst), .arvalid(m0_axi_arvalid), .arready(m0_axi_arready),
        .rdata(m0_axi_rdata), .rresp(m0_axi_rresp), .rlast(m0_axi_rlast),
        .rvalid(m0_axi_rvalid), .rready(m0_axi_rready));
    wire [31:0] m1_axi_araddr;
    wire [7:0] m1_axi_arlen;
    wire [2:0] m1_axi_arsize, m1_axi_arprot;
    wire [1:0] m1_axi_arburst, m1_axi_rresp;
    wire [127:0] m1_axi_rdata;
    wire [3:0] m1_axi_arcache, m1_axi_arqos;
    wire m1_axi_arvalid, m1_axi_arready, m1_axi_rlast, m1_axi_rvalid, m1_axi_rready, m1_axi_aruser, m1_axi_arlock;
    bench_ddr #(.PORT(1)) ddr1 (.clk(clk), .resetn(resetn), .pause_reads(pause1), .fault_addr(bad1),
        .araddr(m1_axi_araddr), .arlen(m1_axi_arlen), .arsize(m1_axi_arsize),
        .arburst(m1_axi_arburst), .arvalid(m1_axi_arvalid), .arready(m1_axi_arready),
        .rdata(m1_axi_rdata), .rresp(m1_axi_rresp), .rlast(m1_axi_rlast),
        .rvalid(m1_axi_rvalid), .rready(m1_axi_rready));
    kv260_hp_bench dut(.*);

    task wr(input [11:0] addr,input [31:0] data,input [1:0] resp);
        begin
            s_axi_awaddr=addr; s_axi_wdata=data; s_axi_awvalid=1;
            @(posedge clk); while (!s_axi_awready) @(posedge clk);
            @(negedge clk); s_axi_awvalid=0; s_axi_wvalid=1;
            @(posedge clk); while (!s_axi_wready) @(posedge clk);
            @(negedge clk); s_axi_wvalid=0;
            while (!s_axi_bvalid) @(negedge clk);
            if (s_axi_bresp !== resp) $fatal(1,"wr %h got %h, expected %h",addr,s_axi_bresp,resp);
            s_axi_bready=1; @(negedge clk); s_axi_bready=0;
        end
    endtask
    task rd(input [11:0] addr, input [1:0] exp_resp, output [31:0] data);
        begin
            s_axi_araddr=addr; s_axi_arvalid=1;
            @(posedge clk); while (!s_axi_arready) @(posedge clk);
            @(negedge clk); s_axi_arvalid=0;
            while (!s_axi_rvalid) @(negedge clk);
            if (s_axi_rresp !== exp_resp) $fatal(1,"rd %h got %h, expected %h",addr,s_axi_rresp,exp_resp);
            data=s_axi_rdata;
            // Ensure the port snapshots indexed read data before ARADDR changes.
            s_axi_araddr='hfff;
            @(negedge clk);
            if (s_axi_rdata !== data) $fatal(1,"unstable read");
            s_axi_rready=1; @(negedge clk); s_axi_rready=0;
        end
    endtask
    task expect_word(input [11:0] addr, input [31:0] want);
        reg [31:0] got;
        begin
            rd(addr,0,got);
            if (got !== want) $fatal(1,"CSR %h got %h, expected %h",addr,got,want);
        end
    endtask
    reg [31:0] next0, next1, end0, end1;
    always @(posedge clk) begin
        if (resetn && m0_axi_arvalid && m0_axi_arready) begin
            if (m0_axi_araddr !== next0 || next0 + (m0_axi_arlen+1)*16 > end0)
                $fatal(1,"unexpected or duplicate HP0 burst");
            next0 <= next0 + (m0_axi_arlen+1)*16;
        end
        if (resetn && m1_axi_arvalid && m1_axi_arready) begin
            if (m1_axi_araddr !== next1 || next1 + (m1_axi_arlen+1)*16 > end1)
                $fatal(1,"unexpected or duplicate HP1 burst");
            next1 <= next1 + (m1_axi_arlen+1)*16;
        end
    end
    task terminal(input fault);
        reg [31:0] status;
        begin
            rd(0,0,status);
            while (status[0]) rd(0,0,status);
            if (!fault && (next0 !== end0 || next1 !== end1))
                $fatal(1,"descriptor completed with unissued read bytes");
            if (status !== (fault ? 6 : 2)) $fatal(1,"terminal status %h expected fault=%b",status,fault);
        end
    endtask
    task dispatch(input integer mode,base0,len0,base1,len1);
        begin
            next0=base0; end0=base0+len0;
            next1=base1; end1=mode==1 ? base1+len1 : base1;
            wr(8,mode,0); wr(12,base0,0); wr(16,len0,0); wr(20,base1,0); wr(24,len1,0);
            wr(0,1,0);
        end
    endtask
    function [31:0] checksum(input integer port,base_addr,length);
        integer i;
        reg [7:0] b;
        begin
            checksum=0;
            for(i=0;i<length;i=i+1) begin
                b = port==0 ? ddr0.mem[base_addr+i] : ddr1.mem[base_addr+i];
                checksum[(i%4)*8 +: 8] = checksum[(i%4)*8 +: 8] ^ b;
            end
        end
    endfunction
    function [31:0] partial(input integer base_addr, b, k);
        integer i, x, y;
        begin
            partial=0;
            for(i=0;i<32;i=i+1) if ((i%8)/2==k) begin
                x = $signed(ddr0.mem[base_addr + 64*b + i]);
                y = $signed(ddr0.mem[base_addr + 64*b + 32 + i]);
                partial = partial + x*y;
            end
        end
    endfunction
    integer i,k,burst1_previous;
    reg [31:0] value;
    localparam B0 = 'hf90, B1 = 'h2ff0, ROW = 'h1fc0;
    initial begin
        repeat(5) @(negedge clk); resetn=1;
        expect_word(4,ENABLE_ROW ? 32'h4b484331 : 32'h4b484231);
        expect_word('h30,ENABLE_ROW ? 3 : 1);
        dispatch(0,B0,752,B1,0);
        terminal(0);
        expect_word('h20,752); expect_word('h24,0);
        expect_word('h28,checksum(0,B0,752)); expect_word('h2c,0);
        if(ddr1.issued) $fatal(1,"single operation touched HP1");

        // Hold HP1 at its first response, run HP0 to completion, then release
        // HP1. Both ports must have requests outstanding before HP0 finishes.
        pause1=1;
        dispatch(1,B0,400,B1,1008);
        while(ddr1.issued==0) @(negedge clk);
        rd('h20,0,value);
        if(value==400) $fatal(1,"late HP1 dispatch");
        while(value!=400) rd('h20,0,value);
        expect_word(0,1); expect_word('h24,0);
        wr(8,0,2);
        pause1=0;
        terminal(0);
        expect_word('h20,400); expect_word('h24,1008);
        expect_word('h28,checksum(0,B0,400)); expect_word('h2c,checksum(1,B1,1008));
        rd('h1c,0,value); if(!value) $fatal(1,"zero elapsed cycles");
        bad1=B1+32;
        dispatch(1,B0,64,B1,144);
        terminal(1);
        bad1=32'hffffffff;
        dispatch(1,B0,16,B1,32);
        terminal(0);
        expect_word('h28,checksum(0,B0,16)); expect_word('h2c,checksum(1,B1,32));

        if (ENABLE_ROW) begin
            // Small signed extrema and varied data in the first block.
            ddr0.mem[ROW] = 8'h80; ddr0.mem[ROW+32] = 8'h80;
            ddr0.mem[ROW+8] = 8'h7f; ddr0.mem[ROW+40] = 8'h80;
            burst1_previous=ddr1.issued;
            pause0=1; dispatch(2,ROW,1280,'hffffffff,0);
            rd('h100,2,value); expect_word(0,1);
            pause0=0; terminal(0);
            expect_word('h20,1280); expect_word('h24,0); expect_word('h34,20);
            expect_word('h28,checksum(0,ROW,1280));
            for(i=0;i<20;i=i+1)
                for(k=0;k<4;k=k+1)
                    expect_word('h100+i*16+k*4,partial(ROW,i,k));
            if (ddr1.issued != burst1_previous) $fatal(1,"row command touched HP1");
            bad0=ROW+112;
            dispatch(2,ROW,1280,0,0);
            terminal(1);
            rd('h100,2,value);
            bad0=32'hffffffff;
            dispatch(2,ROW,1280,0,0);
            terminal(0);
            expect_word('h34,20);
            expect_word('h23c,partial(ROW,19,3));
        end
        if(!ddr0.ar_stalls || !ddr1.ar_stalls) $fatal(1,"unexercised AR backpressure");
        $display("PASS shell row=%0d HP0_bursts=%0d HP1_bursts=%0d ARstalls=%0d/%0d",
                 ENABLE_ROW,ddr0.issued,ddr1.issued,ddr0.ar_stalls,ddr1.ar_stalls);
        $finish;
    end
    initial begin #350000; $fatal(1,"shell test timeout"); end
endmodule
