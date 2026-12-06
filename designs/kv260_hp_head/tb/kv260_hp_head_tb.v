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

module kv260_hp_head_tb;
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
            next1=base1; end1=(mode==1 || mode==3) ? base1+len1 : base1;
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

    localparam R=8, L=688+680*R, B0=32'h100, B1=32'h2000;
    reg [31:0] got;
    integer i,j,b,p,k;
    integer row_weight[0:15];
    reg [7:0] v;
    reg [63:0] value, total;
    task check_results;
        integer p,k,id;
        begin
            expect_word(32, L); expect_word(36, L);
            expect_word(40, checksum(0,B0,L)); expect_word(44, checksum(1,B1,L));
            for (p=0;p<2;p=p+1) begin
                expect_word('h100+'h80*p,'hf00);
                expect_word('h104+'h80*p,R);
                expect_word('h108+'h80*p,L/16);
                total=0;
                for (j=0;j<R;j=j+1) total=total+($signed(row_weight[p*R+j])*64'sd640 <<< 40);
                expect_word('h10c+'h80*p,total[31:0]);
                expect_word('h110+'h80*p,total[63:32]);
                for (k=0;k<4;k=k+1) begin
                    // Global descending weights per lane, with duplicate rank 2 values on port 0.
                    if (!p) case(k) 0:id=2; 1:id=6; 2:id=7; 3:id=4; endcase
                    else case(k) 0:id=8; 1:id=11; 2:id=13; 3:id=14; endcase
                    value=$signed(row_weight[id])*64'sd640 <<< 40;
                    expect_word('h120+'h80*p+12*k,id);
                    expect_word('h124+'h80*p+12*k,value[31:0]);
                    expect_word('h128+'h80*p+12*k,value[63:32]);
                end
            end
        end
    endtask
    reg [8*1024-1:0] fixture;
    integer fd,call_num,read_ok,byte_num;
    reg [127:0] beat;
    reg [63:0] score_in;
    reg [31:0] id_in;
    task captured_scores;
        begin
            fd=$fopen(fixture,"r"); if(!fd) $fatal(1,"missing fixture");
            wr('h38,R,0);
            for(call_num=0;call_num<32;call_num=call_num+1) begin
                for(p=0;p<2;p=p+1) for(i=0;i<L;i=i+16) begin
                    if($fscanf(fd,"%h",beat)!=1) $fatal(1,"truncated operands");
                    for(byte_num=0;byte_num<16;byte_num=byte_num+1)
                        if(p) ddr1.mem[B1+i+byte_num]=beat[8*byte_num+:8];
                        else ddr0.mem[B0+i+byte_num]=beat[8*byte_num+:8];
                end
                dispatch(3,B0,L,B1,L); terminal(0);
                expect_word(32,L);expect_word(36,L);
                expect_word(40,checksum(0,B0,L));expect_word(44,checksum(1,B1,L));
                for(p=0;p<2;p=p+1) begin
                    expect_word('h100+'h80*p,'hf00);
                    expect_word('h104+'h80*p,R);expect_word('h108+'h80*p,L/16);
                    if($fscanf(fd,"%h",score_in)!=1) $fatal(1,"truncated checksum");
                    expect_word('h10c+'h80*p,score_in[31:0]);expect_word('h110+'h80*p,score_in[63:32]);
                    for(k=0;k<4;k=k+1) begin
                        if($fscanf(fd,"%h %h",id_in,score_in)!=2) $fatal(1,"truncated rank");
                        expect_word('h120+'h80*p+12*k,id_in);
                        expect_word('h124+'h80*p+12*k,score_in[31:0]);
                        expect_word('h128+'h80*p+12*k,score_in[63:32]);
                    end
                end
            end
            if($fscanf(fd,"%h",beat)==1) $fatal(1,"trailing fixture block");
            $display("PASS KHH1 captured model replay: 32 full shell commands, 512 sampled real rows, 256 ranked score/ID pairs, 64 independent lane checksums; test-local global row IDs");
            $finish;
        end
    endtask
    initial begin
        repeat(5) @(negedge clk); resetn=1;
        if($value$plusargs("fixture=%s",fixture)) captured_scores();
        expect_word(4,32'h4b484831); expect_word('h30,5);
        row_weight[0]=1; row_weight[1]=2; row_weight[2]=7; row_weight[3]=3;
        row_weight[4]=5; row_weight[5]=-1; row_weight[6]=6; row_weight[7]=6;
        row_weight[8]=8; row_weight[9]=2; row_weight[10]=3; row_weight[11]=7;
        row_weight[12]=1; row_weight[13]=6; row_weight[14]=5; row_weight[15]=4;
        for (p=0;p<2;p=p+1) begin
            for (i=0;i<L;i=i+1) begin
                if (i<680) begin
                    case(i%34) 0:v=0; 1:v='h3c; default:v=1; endcase
                end else if (i<688) v='ha5;
                else begin
                    j=(i-688)/680;
                    case((i-688)%34) 0:v=0; 1:v='h3c; default:v=row_weight[p*R+j]; endcase
                end
                if(p) ddr1.mem[B1+i]=v; else ddr0.mem[B0+i]=v;
            end
        end
        wr(8,3,0);wr(12,B0,0);wr(16,L,0);wr(20,B1,0);wr(24,L,0);
        wr('h38,7,0);wr(0,1,2); // odd rows and mismatched span
        wr('h38,R,0);wr(24,L-16,0);wr(0,1,2);wr(24,L,0);
        rd('h100,2,got);
        bad0=B0+32; dispatch(3,B0,L,B1,L);terminal(1);rd('h100,2,got);
        bad0=32'hffffffff;
        pause1=1;dispatch(3,B0,L,B1,L); repeat(50) @(negedge clk);
        expect_word(0,1);wr('h38,16,2);pause1=0;
        terminal(0);check_results();
        // A short window returns deterministic zero for unoccupied ranks.
        wr('h38,2,0);dispatch(3,B0,688+2*680,B1,688+2*680);terminal(0);
        expect_word('h100,32'h300);expect_word('h180,32'h300);
        for(p=0;p<2;p=p+1) for(k=2;k<4;k=k+1) begin
            expect_word('h120+'h80*p+12*k,0);
            expect_word('h124+'h80*p+12*k,0);expect_word('h128+'h80*p+12*k,0);
        end
        if(!ddr0.ar_stalls || !ddr1.ar_stalls) $fatal(1,"unexercised address stalls");
        $display("PASS KHH1: 16 rows exact scores/IDs/valid/counters on two ports with stalled AR/R, ties, descriptor rejections and read-fault recovery");
        $finish;
    end
    initial begin repeat(100000) @(posedge clk); $fatal(1,"timeout"); end
endmodule
