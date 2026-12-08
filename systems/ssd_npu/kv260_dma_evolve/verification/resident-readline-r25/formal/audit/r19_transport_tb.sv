`timescale 1ns/1ps
module transport_tb;
    logic clk=0,reset=1,mem_valid=0,mem_write=0,rsp_ready=0,line_flush=0;
    logic [31:0] mem_addr;
    logic [127:0] mem_wdata;
    wire mem_ready,rsp_valid,rsp_error;
    wire [127:0] rsp_data;
    wire m_axi_arvalid,m_axi_rready,m_axi_awvalid,m_axi_wvalid,m_axi_bready;
    wire [31:0] m_axi_araddr,m_axi_awaddr;
    wire [7:0] m_axi_arlen,m_axi_awlen;
    wire [2:0] m_axi_arsize,m_axi_awsize;
    wire [1:0] m_axi_arburst,m_axi_awburst;
    wire [127:0] m_axi_wdata;
    wire [15:0] m_axi_wstrb;
    wire m_axi_wlast;
    logic m_axi_arready=0,m_axi_rvalid=0,m_axi_rlast=0,m_axi_awready=0,m_axi_wready=0,m_axi_bvalid=0;
    logic [1:0] m_axi_rresp=0,m_axi_bresp=0;
    logic [127:0] m_axi_rdata;
    logic [127:0] memory[0:511];
    wire line_allowed = {mem_addr[31:8],8'h00} >= 32'hf10 &&
                        {mem_addr[31:8],8'hff} < 32'h1ff0;
    gemma_tensor_axi #(.READ_LINES(1)) dut(.*);
    always #5 clk=!clk;
    task tick; begin @(negedge clk); end endtask
    task flush; begin line_flush=1; tick; line_flush=0; end endtask
    task start(input integer a,input bit wr,input logic [127:0] data);
        begin
            if (!mem_ready) $fatal(1,"command busy");
            mem_addr=a; mem_write=wr; mem_wdata=data; mem_valid=1; tick; mem_valid=0;
        end
    endtask
    task reply(input bit err,input logic [127:0] expected);
        begin
            repeat(3) begin
                if (!rsp_valid || rsp_error!==err || (!err && rsp_data!==expected))
                    $fatal(1,"reply addr=%h err=%b/%b data=%h/%h",mem_addr,rsp_error,err,rsp_data,expected);
                tick;
            end
            rsp_ready=1; tick; rsp_ready=0;
            if (!mem_ready || rsp_valid) $fatal(1,"did not retire");
        end
    endtask
    integer reads=0, bursts=0, singles=0, hits=0, misses=0;
    // expect: -1 accepts either, 0 requires a hit, 1 requires a miss.
    // beatcount overrides RLAST for early/late frame injection.
    task read_cmd(input integer a, miss, errbeat, beatcount, flushbeat);
        integer n,count,first,wanted;
        bit err;
        begin
            start(a,0,0);
            reads++;
            if(a%16) begin
                if(m_axi_arvalid) $fatal(1,"unaligned AR");
                reply(1,0);
            end else if(m_axi_arvalid) begin
                if(miss==0) $fatal(1,"expected hit at %h",a);
                misses++;
                first=line_allowed ? a & ~255 : a;
                wanted=(a-first)/16;
                count=line_allowed ? 16 : 1;
                if(count==16) bursts++; else singles++;
                repeat(3) begin
                    if(!m_axi_arvalid || m_axi_araddr!==first || m_axi_arlen!==count-1 ||
                       m_axi_arsize!==4 || m_axi_arburst!==1 || (first%4096)+16*count>4096)
                        $fatal(1,"AR payload");
                    tick;
                end
                m_axi_arready=1; tick; m_axi_arready=0;
                err=(wanted==errbeat || (beatcount!=0 && beatcount!=count));
                if(beatcount) count=beatcount;
                for (n=0;n<count;n++) begin
                    if((n%3)==0) tick;
                    m_axi_rvalid=1; m_axi_rdata=memory[(first/16+n)%512];
                    m_axi_rresp=n==errbeat ? 2 : 0; m_axi_rlast=n==count-1;
                    line_flush=n==flushbeat;
                    if(!m_axi_rready || rsp_valid) $fatal(1,"premature completion");
                    tick; m_axi_rvalid=0; line_flush=0;
                end
                reply(err,memory[(a/16)%512]);
            end else begin
                hits++;
                if(miss==1) $fatal(1,"expected miss at %h",a);
                reply(0,memory[(a/16)%512]);
            end
        end
    endtask
    task write_cmd(input integer a,input logic [127:0] value,input bit reverse_channels,failed);
        begin
            start(a,1,value);
            if(!m_axi_awvalid || !m_axi_wvalid || m_axi_awaddr!==a || m_axi_awlen!==0 ||
               m_axi_awburst!==1 || m_axi_awsize!==4 || m_axi_wdata!==value ||
               !m_axi_wlast || m_axi_wstrb!==16'hffff) $fatal(1,"write channel");
            m_axi_wready=reverse_channels; m_axi_awready=!reverse_channels; tick;
            if(m_axi_wvalid===reverse_channels || m_axi_awvalid!==reverse_channels) $fatal(1,"duplicate half");
            m_axi_wready=0; m_axi_awready=0; tick;
            m_axi_wready=!reverse_channels; m_axi_awready=reverse_channels; tick;
            m_axi_wready=0; m_axi_awready=0;
            if(!m_axi_bready) $fatal(1,"missing B");
            m_axi_bvalid=1; m_axi_bresp=failed ? 2 : 0; tick; m_axi_bvalid=0;
            if(!failed) memory[(a/16)%512]=value;
            reply(failed,0);
        end
    endtask
    integer i,a,seed=19;
    logic [127:0] modified;
    initial begin
        for(i=0;i<512;i++) memory[i]={i+32'd19,i+32'd17,i+32'd13,i+32'd11};
        tick; reset=0; #1;
        read_cmd('hf10,1,-1,0,-1); read_cmd('hff0,1,-1,0,-1);
        read_cmd('h1000,1,-1,0,-1); read_cmd('h10f0,0,-1,0,-1);
        read_cmd('h11f0,1,-1,0,-1); read_cmd('h1100,0,-1,0,-1);
        read_cmd('h1001,-1,-1,0,-1);
        // A producer reads then rewrites one byte; preserve its neighbor line.
        modified=memory['h1050/16]; modified[23:16]=8'he7;
        write_cmd('h1050,modified,1,0); read_cmd('h1100,0,-1,0,-1);
        read_cmd('h1050,1,-1,0,-1); write_cmd('h1050,~modified,0,1);
        read_cmd('h1050,1,-1,0,-1);
        read_cmd('h1fe0,1,-1,0,-1); read_cmd('h2000,1,-1,0,-1);
        flush;
        // A foreign descriptor writes a partial beat while owning memory.
        memory['h1050/16][7:0]=8'h9b; read_cmd('h1050,1,-1,0,-1);
        for(i=0;i<16;i++) begin
            flush;
            read_cmd('h1200+i*16,1,(i+1)%16,0,-1);
            read_cmd('h1200+((i+1)%16)*16,1,(i+1)%16,0,-1);
            read_cmd('h1200+i*16,1,-1,0,-1);
        end
        flush;
        read_cmd('h13f0,1,-1,8,-1); read_cmd('h1310,1,-1,19,-1);
        read_cmd('h1300,1,-1,0,15); read_cmd('h1310,1,-1,0,-1);
        // Synchronous abort mid-burst resets the fabric at the same edge.
        start('h1400,0,0); m_axi_arready=1; tick; m_axi_arready=0;
        m_axi_rvalid=1; m_axi_rlast=0; tick; m_axi_rvalid=0;
        reset=1; tick; reset=0; #1; read_cmd('h1310,1,-1,0,-1);
        read_cmd('h1400,1,-1,0,-1);
        for(i=0;i<450;i++) begin
            a='h1000+16*($urandom(seed)%96);
            case($urandom(seed)%8)
              0: begin flush; memory[a/16][31:0]=$urandom(seed); end
              1,2: write_cmd(a,{$urandom(seed),$urandom(seed),$urandom(seed),$urandom(seed)},i%2,0);
              default: read_cmd(a,-1,-1,0,-1);
            endcase
        end
        $display("PASS seed=19 reads=%0d hits=%0d misses=%0d bursts=%0d singles=%0d",reads,hits,misses,bursts,singles);
        $finish;
    end
endmodule
