`timescale 1ns/1ps
// Four independent read-only DDR targets. Requests queue in issue order and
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
    reg [7:0] mem [0:32767];
    reg [31:0] rng;
    integer i;
    initial begin
        rng = 32'h78c31b57 + PORT;
        for (i=0; i<32768; i=i+1) begin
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
                    araddr + (arlen+1)*16 > 32768 || arlen >= 16)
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

module kv260_hp_head4_tb;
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
    reg [3:0] paused=0;
    reg [31:0] fault_addr [0:3];
    wire [31:0] m0_axi_araddr;
    wire [7:0] m0_axi_arlen;
    wire [2:0] m0_axi_arsize, m0_axi_arprot;
    wire [1:0] m0_axi_arburst, m0_axi_rresp;
    wire [127:0] m0_axi_rdata;
    wire [3:0] m0_axi_arcache, m0_axi_arqos;
    wire m0_axi_arvalid, m0_axi_arready, m0_axi_rlast, m0_axi_rvalid, m0_axi_rready, m0_axi_aruser, m0_axi_arlock;
    bench_ddr #(.PORT(0)) ddr0 (.clk(clk), .resetn(resetn), .pause_reads(paused[0]), .fault_addr(fault_addr[0]),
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
    bench_ddr #(.PORT(1)) ddr1 (.clk(clk), .resetn(resetn), .pause_reads(paused[1]), .fault_addr(fault_addr[1]),
        .araddr(m1_axi_araddr), .arlen(m1_axi_arlen), .arsize(m1_axi_arsize),
        .arburst(m1_axi_arburst), .arvalid(m1_axi_arvalid), .arready(m1_axi_arready),
        .rdata(m1_axi_rdata), .rresp(m1_axi_rresp), .rlast(m1_axi_rlast),
        .rvalid(m1_axi_rvalid), .rready(m1_axi_rready));
    wire [31:0] m2_axi_araddr;
    wire [7:0] m2_axi_arlen;
    wire [2:0] m2_axi_arsize, m2_axi_arprot;
    wire [1:0] m2_axi_arburst, m2_axi_rresp;
    wire [127:0] m2_axi_rdata;
    wire [3:0] m2_axi_arcache, m2_axi_arqos;
    wire m2_axi_arvalid, m2_axi_arready, m2_axi_rlast, m2_axi_rvalid, m2_axi_rready, m2_axi_aruser, m2_axi_arlock;
    bench_ddr #(.PORT(2)) ddr2 (.clk(clk), .resetn(resetn), .pause_reads(paused[2]), .fault_addr(fault_addr[2]),
        .araddr(m2_axi_araddr), .arlen(m2_axi_arlen), .arsize(m2_axi_arsize),
        .arburst(m2_axi_arburst), .arvalid(m2_axi_arvalid), .arready(m2_axi_arready),
        .rdata(m2_axi_rdata), .rresp(m2_axi_rresp), .rlast(m2_axi_rlast),
        .rvalid(m2_axi_rvalid), .rready(m2_axi_rready));
    wire [31:0] m3_axi_araddr;
    wire [7:0] m3_axi_arlen;
    wire [2:0] m3_axi_arsize, m3_axi_arprot;
    wire [1:0] m3_axi_arburst, m3_axi_rresp;
    wire [127:0] m3_axi_rdata;
    wire [3:0] m3_axi_arcache, m3_axi_arqos;
    wire m3_axi_arvalid, m3_axi_arready, m3_axi_rlast, m3_axi_rvalid, m3_axi_rready, m3_axi_aruser, m3_axi_arlock;
    bench_ddr #(.PORT(3)) ddr3 (.clk(clk), .resetn(resetn), .pause_reads(paused[3]), .fault_addr(fault_addr[3]),
        .araddr(m3_axi_araddr), .arlen(m3_axi_arlen), .arsize(m3_axi_arsize),
        .arburst(m3_axi_arburst), .arvalid(m3_axi_arvalid), .arready(m3_axi_arready),
        .rdata(m3_axi_rdata), .rresp(m3_axi_rresp), .rlast(m3_axi_rlast),
        .rvalid(m3_axi_rvalid), .rready(m3_axi_rready));
    kv260_hp_bench dut(.*);

    integer writes = 0;
    task aw(input [11:0] addr);
        begin
            s_axi_awaddr=addr; s_axi_awvalid=1;
            @(posedge clk); while (!s_axi_awready) @(posedge clk);
            @(negedge clk); s_axi_awvalid=0;
        end
    endtask
    task w(input [31:0] data);
        begin
            s_axi_wdata=data; s_axi_wvalid=1;
            @(posedge clk); while (!s_axi_wready) @(posedge clk);
            @(negedge clk); s_axi_wvalid=0;
        end
    endtask
    task wr(input [11:0] addr, input [31:0] data, input [1:0] expected);
        begin
            if (writes%2) begin w(data); aw(addr); end
            else begin aw(addr); w(data); end
            writes=writes+1;
            while (!s_axi_bvalid) @(negedge clk);
            repeat (2) begin
                if (!s_axi_bvalid || s_axi_bresp !== expected)
                    $fatal(1,"write %h data=%h resp=%h expected=%h", addr,data,s_axi_bresp,expected);
                @(negedge clk);
            end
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
    reg [31:0] next_addr [0:3];
    reg [31:0] last_addr [0:3];
    wire [31:0] bus_addr[0:3];
    wire [7:0] bus_len[0:3];
    wire [3:0] handshake;
    assign bus_addr[0]=m0_axi_araddr, bus_len[0]=m0_axi_arlen;
    assign handshake[0]=m0_axi_arvalid && m0_axi_arready;
    assign bus_addr[1]=m1_axi_araddr, bus_len[1]=m1_axi_arlen;
    assign handshake[1]=m1_axi_arvalid && m1_axi_arready;
    assign bus_addr[2]=m2_axi_araddr, bus_len[2]=m2_axi_arlen;
    assign handshake[2]=m2_axi_arvalid && m2_axi_arready;
    assign bus_addr[3]=m3_axi_araddr, bus_len[3]=m3_axi_arlen;
    assign handshake[3]=m3_axi_arvalid && m3_axi_arready;
    genvar g;
    generate for (g=0; g<4; g=g+1) begin: check_issue
        always @(posedge clk) if(resetn && handshake[g]) begin
            if(bus_addr[g] !== next_addr[g] || next_addr[g]+(bus_len[g]+1)*16 > last_addr[g])
                $fatal(1,"unexpected burst port=%d address=%h expected=%h limit=%h", g,bus_addr[g],next_addr[g],last_addr[g]);
            next_addr[g] <= next_addr[g]+(bus_len[g]+1)*16;
        end
    end endgenerate
    function [31:0] base(input integer port);
        base='h100+port*'h2000;
    endfunction
    task put(input integer port, addr, input [7:0] data);
        case (port)
            0: ddr0.mem[addr]=data;
            1: ddr1.mem[addr]=data;
            2: ddr2.mem[addr]=data;
            3: ddr3.mem[addr]=data;
        endcase
    endtask
    function [31:0] checksum(input integer port, length);
        integer i,addr;
        reg [7:0] b;
        begin
            checksum=0;
            for(i=0;i<length;i=i+1) begin
                addr=base(port)+i;
                case(port)
                    0:b=ddr0.mem[addr]; 1:b=ddr1.mem[addr];
                    2:b=ddr2.mem[addr]; 3:b=ddr3.mem[addr];
                endcase
                checksum[8*(i%4)+:8]=checksum[8*(i%4)+:8]^b;
            end
        end
    endfunction
    task configure(input integer mode, rows, length, active_ports);
        integer port;
        begin
            wr(8,mode,0); wr('h38,rows,0);
            for(port=0;port<4;port=port+1) begin
                wr('h40+8*port,base(port),0);
                wr('h44+8*port,length,0);
                next_addr[port]=base(port);
                last_addr[port]=base(port)+(port<active_ports ? length : 0);
            end
        end
    endtask
    task terminal(input fault);
        reg [31:0] status, cycles;
        integer port;
        begin
            rd(0,0,status); while(status[0]) rd(0,0,status);
            if(status !== (fault ? 6 : 2))
                $fatal(1,"terminal status %h expected fault=%b",status,fault);
            if(ddr0.issued!=ddr0.retired || ddr1.issued!=ddr1.retired ||
               ddr2.issued!=ddr2.retired || ddr3.issued!=ddr3.retired)
                $fatal(1,"reported terminal with unretired DDR request");
            if(!fault) for(port=0;port<4;port=port+1)
                if(next_addr[port]!==last_addr[port]) $fatal(1,"incomplete span port=%d",port);
            rd('h1c,0,cycles); if(!cycles || ^cycles===1'bx) $fatal(1,"missing cycle count");
        end
    endtask
    task check_counts(input integer active_ports, length);
        integer port, used;
        reg [31:0] value;
        begin
            for(port=0;port<4;port=port+1) begin
                used=port<active_ports ? length : 0;
                value=checksum(port,used);
                expect_word('h60+8*port,used); expect_word('h64+8*port,value);
                if(port<2) begin
                    expect_word('h20+4*port,used); expect_word('h28+4*port,value);
                end
            end
        end
    endtask
    localparam R=8, L=688+680*R;
    reg [8*1024-1:0] fixture;
    integer i,j,k,p;
    integer fd,call_num,read_ok,byte_num;
    reg [127:0] beat;
    reg [63:0] score_in;
    reg [31:0] id_in;
    task captured_scores;
        begin
            fd=$fopen(fixture,"r"); if(!fd) $fatal(1,"missing fixture");
            configure(4,R,L,4);
            for(call_num=0;call_num<32;call_num=call_num+1) begin
                for(p=0;p<4;p=p+1) for(i=0;i<L;i=i+16) begin
                    if($fscanf(fd,"%h",beat)!=1) $fatal(1,"truncated operands");
                    for(byte_num=0;byte_num<16;byte_num=byte_num+1)
                        put(p,base(p)+i+byte_num,beat[8*byte_num+:8]);
                end
                configure(4,R,L,4); wr(0,1,0); terminal(0); check_counts(4,L);
                for(p=0;p<4;p=p+1) begin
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
            $display("PASS KHH2 captured replay: 32 commands, 1024 sampled real rows, 512 ranked score/ID pairs, 128 score checksums");

        end
    endtask
    // Equal weights in rows 1 and 4 exercise ties within and across ports.
    // All negative weights in port 3 also exercise signed Q40 comparisons.
    function integer weight(input integer port,row_index);
        integer x;
        begin
            x=(row_index*7 + port*13)%9-4;
            if(row_index==1 || row_index==4) x=7;
            weight = port==3 ? x-12 : x;
        end
    endfunction
    task make_weights;
        integer port, idx, block_byte;
        reg [7:0] byte_value;
        begin
            for(port=0;port<4;port=port+1) for(idx=0;idx<L;idx=idx+1) begin
                if(idx>=680 && idx<688) byte_value='hac;
                else begin
                    block_byte=(idx<680 ? idx : idx-688)%34;
                    if(block_byte==0) byte_value=0;
                    else if(block_byte==1) byte_value='h3c;
                    else byte_value=(idx<680 ? 1 : weight(port,(idx-688)/680));
                end
                put(port, base(port)+idx, byte_value);
            end
        end
    endtask
    task expected_ranks(input integer rows);
        integer port, rank, row_index, best, ranked;
        reg [63:0] score, sum;
        begin
            for(port=0;port<4;port=port+1) begin
                expect_word('h100+'h80*port,rows==2 ? 'h300 : 'hf00);
                expect_word('h104+'h80*port,rows);
                expect_word('h108+'h80*port,(688+680*rows)/16);
                sum=0; ranked=0;
                for(row_index=0;row_index<rows;row_index=row_index+1)
                    sum=sum+(weight(port,row_index)*64'sd640 <<< 40);
                expect_word('h10c+'h80*port,sum[31:0]);
                expect_word('h110+'h80*port,sum[63:32]);
                for(rank=0;rank<4;rank=rank+1) begin
                    best=-1;
                    for(row_index=0;row_index<rows;row_index=row_index+1)
                        if(!ranked[row_index] && (best<0 || weight(port,row_index)>weight(port,best))) best=row_index;
                    if(best>=0) ranked[best]=1;
                    score=best<0 ? 0 : (weight(port,best)*64'sd640 <<< 40);
                    expect_word('h120+'h80*port+12*rank,best<0 ? 0 : port*rows+best);
                    expect_word('h124+'h80*port+12*rank,score[31:0]);
                    expect_word('h128+'h80*port+12*rank,score[63:32]);
                end
            end
        end
    endtask
    reg [31:0] got;
    integer issued_before;
    initial begin
        for(p=0;p<4;p=p+1) fault_addr[p]=32'hffffffff;
        repeat(5) @(negedge clk); resetn=1;
        expect_word(4,32'h4b484832); expect_word('h30,9);
        configure(4,R,L,4); make_weights();
        issued_before=ddr0.issued+ddr1.issued+ddr2.issued+ddr3.issued;
        wr('h38,3,0); wr(0,1,2); wr('h38,R,0);
        wr('h58,base(2)+16,0); wr(0,1,2); // port 2/3 overlap
        wr('h58,base(3)+1,0); wr(0,1,2); // unaligned
        wr('h58,32'h7ffffff0,0); wr(0,1,2); // crosses aperture
        wr('h58,base(3),0); wr('h5c,L-16,0); wr(0,1,2);
        wr('h5c,L,0); wr(8,3,0); wr(0,1,2); wr(8,4,0);
        repeat(16) @(negedge clk);
        if(issued_before!=ddr0.issued+ddr1.issued+ddr2.issued+ddr3.issued)
            $fatal(1,"invalid descriptor issued DDR transaction");
        rd('h280,2,got);
        fault_addr[3]=base(3)+32; wr(0,1,0); terminal(1); rd('h280,2,got);
        fault_addr[3]=32'hffffffff;
        configure(4,R,L,4); paused=4'b0100; wr(0,1,0);
        repeat(80) @(negedge clk); expect_word(0,1); wr('h38,16,2); paused=0;
        terminal(0); check_counts(4,L); expected_ranks(R);
        configure(4,2,688+680*2,4); wr(0,1,0); terminal(0);
        check_counts(4,688+680*2); expected_ranks(2);
        for(k=0;k<2;k=k+1) begin
            configure(k,R,512,k+1);
            wr('hc,base(0),0); wr('h10,512,0);
            wr('h14,base(1),0); wr('h18,512,0);
            expect_word('h40,base(0)); expect_word('h44,512);
            expect_word('h48,base(1)); expect_word('h4c,512);
            wr(0,1,0); terminal(0); check_counts(k+1,512); rd('h280,2,got);
        end
        if(!ddr0.ar_stalls || !ddr1.ar_stalls || !ddr2.ar_stalls || !ddr3.ar_stalls)
            $fatal(1,"unexercised AR stalls");
        $display("PASS KHH2 directed: four stalled HP ports, ties, signed ranks, bounds/overlap, fault drain and recovery, single/dual bandwidth");
        if($value$plusargs("fixture=%s",fixture)) captured_scores();
        $finish;
    end
    initial begin repeat(130000) @(posedge clk); $fatal(1,"timeout"); end
endmodule
