`timescale 1ns/1ps
module pfl_projection_width_tb #(parameter integer FUSED_PRESENT=0, DECODE_ONLY=0);
    localparam integer MAX_N=4096*136+8*136, MAX_WORDS=4096*8, MAX_WB=(MAX_WORDS+1)/2;
    integer ROWS, BATCH, BLOCKS, ACT, LENGTH, N, WORDS, BYTES, WB, case_id, operation;
    localparam [31:0] DEST=32'h01008ff0; // Independent 4KiB boundary after first beat.
    localparam [7:0] CANARY=8'hd7;
    localparam [31:0] BASE=32'h1ff0;
    reg [31:0] weight_source=0;
    wire split_span = weight_source != 0;
    integer act_span_beats;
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

    reg [127:0] memory[0:MAX_N-1];
    reg [63:0] oracle[0:MAX_WORDS-1];
    // Independent, in-order AXI slave with a queue of accepted burst lengths.
    integer ar_q[0:MAX_N], pushed=0, popped=0, beat=0, ar_beats=0, returned=0;
    integer cycles=0, total_ar_stalls=0, total_r_idle=0;
    reg feed=0;
    integer read_fault_beat=-1;
    wire in_weight_span = split_span && ar_beats >= act_span_beats;
    wire [31:0] expected_ar_addr = in_weight_span ?
        weight_source + 16 * (ar_beats-act_span_beats) : BASE + 16 * ar_beats;
    always @(posedge clk) begin
        cycles=cycles+1;
        if(resetn && m_axi_arvalid && !m_axi_arready) total_ar_stalls=total_ar_stalls+1;
        if(resetn && feed && popped<pushed && !m_axi_rvalid) total_r_idle=total_r_idle+1;
        if(resetn && m_axi_arvalid && m_axi_arready) begin
            if(m_axi_arsize!==4 || m_axi_arburst!==1 || m_axi_araddr!==expected_ar_addr ||
               m_axi_araddr[11:0]+(m_axi_arlen+1)*16 > 4096 || ar_beats+m_axi_arlen+1>N)
                $fatal(1,"bad DDR AR address %x expected %x len %d",m_axi_araddr,expected_ar_addr,m_axi_arlen);
            if (split_span && !in_weight_span && ar_beats+m_axi_arlen+1>act_span_beats)
                $fatal(1,"activation DMA crossed into weights");
            if (in_weight_span && ar_beats==act_span_beats &&
                (returned!=act_span_beats || popped!=pushed))
                $fatal(1,"weight DMA issued before final activation response drained");
            ar_q[pushed]=m_axi_arlen+1; pushed=pushed+1; ar_beats=ar_beats+m_axi_arlen+1;
        end
        if(resetn && m_axi_rvalid && m_axi_rready) begin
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
        if(!m_axi_rvalid && feed && popped<pushed && cycles%4!=1) begin
            m_axi_rvalid=1; m_axi_rdata=memory[returned];
            m_axi_rlast=(beat+1==ar_q[popped]);
            m_axi_rresp=(returned==read_fault_beat) ? 2'b10 : 2'b00;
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
    wire [31:0] m_axi_awaddr;
    wire [7:0] m_axi_awlen;
    wire [2:0] m_axi_awprot,m_axi_awsize;
    wire [1:0] m_axi_awburst;
    wire [3:0] m_axi_awcache,m_axi_awqos;
    wire m_axi_awvalid,m_axi_awlock,m_axi_wvalid,m_axi_wlast,m_axi_bready;
    wire [15:0] m_axi_wstrb;
    wire [127:0] m_axi_wdata;
    reg m_axi_awready=0,m_axi_wready=0,m_axi_bvalid=0;
    reg [1:0] m_axi_bresp=0;
    kv260_live_prefill #(.ENABLE_FUSED_FFN(FUSED_PRESENT),.DECODE_ONLY(DECODE_ONLY)) dut(.*);

    reg [7:0] dest_bytes[0:MAX_WB*16+31];
    reg [127:0] data_fifo[0:MAX_WB];
    reg [15:0] strobe_fifo[0:MAX_WB];
    reg last_fifo[0:MAX_WB];
    integer aw_length[0:MAX_WB];
    reg [31:0] aw_address[0:MAX_WB];
    integer n_aw=0,n_w=0,n_b=0,n_committed=0,accepted_bytes=0,committed_beats=0;
    integer declared_beats=0,beat_in_burst,j,ix;
    integer aw_stalls=0,w_stalls=0,b_hold_cycles=0;
    reg allow_final_b=0,b_fault=0,first_b_fault=0;
    reg aw_held=0,w_held=0;
    reg [56:0] aw_prev;
    reg [144:0] w_prev;
    reg [15:0] noise=16'hc815;
    integer wait_partner=0;
    always @(posedge clk) if(resetn) begin
        if (aw_held && ({m_axi_awaddr,m_axi_awlen,m_axi_awsize,m_axi_awburst,m_axi_awlock,m_axi_awcache,m_axi_awprot,m_axi_awqos} !== aw_prev || !m_axi_awvalid))
            $fatal(1,"AW changed under backpressure");
        if (w_held && ({m_axi_wdata,m_axi_wstrb,m_axi_wlast} !== w_prev || !m_axi_wvalid))
            $fatal(1,"W changed under backpressure");
        aw_held=m_axi_awvalid && !m_axi_awready;
        w_held=m_axi_wvalid && !m_axi_wready;
        aw_prev={m_axi_awaddr,m_axi_awlen,m_axi_awsize,m_axi_awburst,m_axi_awlock,m_axi_awcache,m_axi_awprot,m_axi_awqos};
        w_prev={m_axi_wdata,m_axi_wstrb,m_axi_wlast};
        aw_stalls=aw_stalls+aw_held; w_stalls=w_stalls+w_held;
        if (!feed && (m_axi_awvalid || m_axi_wvalid))
            $fatal(1,"write attempt outside legal active descriptor");
        if (m_axi_awvalid && m_axi_awready) begin
            if (m_axi_awaddr!==DEST+16*declared_beats || m_axi_awsize!==4 || m_axi_awburst!==1 ||
                m_axi_awlen>=16 || m_axi_awaddr[11:0]+16*(m_axi_awlen+1)>4096 || declared_beats+m_axi_awlen+1>WB)
                $fatal(1,"out-of-bounds or crossing AW addr=%x beats=%d",m_axi_awaddr,m_axi_awlen+1);
            aw_length[n_aw]=m_axi_awlen+1;
            aw_address[n_aw]=m_axi_awaddr;
            n_aw=n_aw+1;
            declared_beats=declared_beats+m_axi_awlen+1;
        end
        // AXI allows W before AW. Store W independently and join bursts only
        // after each corresponding AW and all of its W beats have arrived.
        if (m_axi_wvalid && m_axi_wready) begin
            if(n_w>=WB) $fatal(1,"extra W beat");
            data_fifo[n_w]=m_axi_wdata;
            strobe_fifo[n_w]=m_axi_wstrb;
            last_fifo[n_w]=m_axi_wlast;
            n_w=n_w+1;
        end
        if(n_committed<n_aw && n_w>=committed_beats+aw_length[n_committed]) begin
            for(beat_in_burst=0;beat_in_burst<aw_length[n_committed];beat_in_burst=beat_in_burst+1) begin
                ix=committed_beats+beat_in_burst;
                if (last_fifo[ix] !== (beat_in_burst==aw_length[n_committed]-1))
                    $fatal(1,"wrong WLAST at beat %0d",ix);
                if (strobe_fifo[ix] !== ((BYTES%16 && ix==WB-1) ? 16'h00ff : 16'hffff))
                    $fatal(1,"wrong WSTRB %x at beat %0d",strobe_fifo[ix],ix);
                for(j=0;j<16;j=j+1) if (strobe_fifo[ix][j]) begin
                    dest_bytes[16+aw_address[n_committed]-DEST+16*beat_in_burst+j] = data_fifo[ix][8*j+:8];
                    accepted_bytes=accepted_bytes+1;
                end
            end
            committed_beats=committed_beats+aw_length[n_committed];
            n_committed=n_committed+1;
        end
        if (m_axi_bvalid && m_axi_bready) n_b=n_b+1;
        if (!allow_final_b && committed_beats==WB && n_b==n_committed-1) b_hold_cycles=b_hold_cycles+1;
    end

    integer prev_b=0;
    always @(negedge clk) begin
        noise={noise[14:0],noise[15]^noise[13]^noise[12]^noise[10]};
        m_axi_awready=feed && (noise[3:1]!=0) && (cycles%3!=0) &&
                      (wait_partner!=1 || m_axi_wvalid || n_w>0);
        m_axi_wready=feed && noise[2] && (cycles%4!=0) &&
                      (wait_partner!=2 || m_axi_awvalid || n_aw>0);
        if (n_b!=prev_b || !feed) m_axi_bvalid=0;
        prev_b=n_b;
        if (!m_axi_bvalid && feed && n_b<n_committed && noise[5]) begin
            if (!(committed_beats==WB && n_b==n_committed-1) || allow_final_b) begin
                m_axi_bvalid=1;
                m_axi_bresp=((first_b_fault && n_b==0) ||
                             (b_fault && committed_beats==WB && n_b==n_committed-1)) ? 2'b10 : 2'b00;
            end
        end
    end

    task automatic reset_job(input bit bad);
        integer idx;
        begin
            @(negedge clk);
            if (n_aw != n_b || pushed != popped) $fatal(1,"new descriptor before previous drained");
            feed=0; b_fault=bad; allow_final_b=0; read_fault_beat=-1; first_b_fault=0;
            n_aw=0;n_w=0;n_b=0;prev_b=0;n_committed=0;declared_beats=0;
            committed_beats=0;accepted_bytes=0;
            pushed=0;popped=0;beat=0;ar_beats=0;returned=0;seen_returned=0;
            for(idx=0;idx<WB*16+32;idx=idx+1) dest_bytes[idx]=CANARY;
        end
    endtask

    task automatic run_job(input bit bad,input integer require_valid);
        reg [31:0] status,ticks;
        integer idx;
        begin
            reset_job(bad); wait_partner=require_valid;
            // Allow input read and output acceptance as soon as command is active.
            feed=1;
            wr(4,3,0);
            wait(committed_beats==WB && n_b==n_committed-1);
            repeat(17) @(negedge clk);
            rd(8,1); // The final write response has deliberately not been delivered.
            wr('h3c,DEST+4096,2);
            rd('h3c,DEST);
            wr('h54,64,2);
            rd('h54,BLOCKS);
            if (split_span) begin
                wr('h64,weight_source+16,2);
                wr('h68,0,2);
                rd('h64,weight_source);
                rd('h68,1);
            end
            @(negedge clk); allow_final_b=1;
            status=1;
            while(status==1) read_word(8,0,status);
            if(status!==(bad?6:2) || n_b != n_aw || pushed != popped)
                $fatal(1,"bad terminal status=%x AXI commits W=%0d B=%0d AW=%0d",status,n_w,n_b,n_aw);
            if(n_aw<2 && WB>1) $fatal(1,"4KiB write split missing");
            rd('h44,BYTES);
            rd('h48,n_b);
            rd('h4c,bad?1:0);
            if (!bad) begin
                rd('h20,LENGTH);rd('h24,ROWS);rd('h28,WORDS);rd('h2c,0);
                rd('h30,ACT*BATCH);rd('h34,N-ACT*BATCH);
                if(accepted_bytes!=BYTES || returned!=N) $fatal(1,"actual AXI beat mismatch");
                for(idx=0;idx<BYTES;idx=idx+1) begin
                    if(dest_bytes[16+idx] !== ((oracle[idx/8] >> ((idx%8)*8)) & 64'hff))
                        $fatal(1,"Q40 mismatch row=%0d token=%0d byte=%0d got=%x",idx/(8*BATCH),(idx/8)%BATCH,idx%8,dest_bytes[16+idx]);
                end
                read_word('h1c,0,ticks);
                $display("PASS DMA job=%0d operation=%0d weight_source=%x blocks=%0d rows=%0d batch=%0d packed_q40=%0d strobed_bytes=%0d AW/B=%0d fabric_cycles=%0d",
                          case_id,operation,weight_source,BLOCKS,ROWS,BATCH,WORDS,accepted_bytes,n_b,ticks);
            end else begin
                $display("PASS final BRESP SLVERR after drain, status=%x B=%0d",status,n_b);
            end
            for(idx=0;idx<WB*16+32;idx=idx+1)
                if((idx<16 || idx>=16+BYTES) && dest_bytes[idx]!==CANARY)
                    $fatal(1,"canary overwritten at offset %0d",idx-16);
            @(negedge clk); feed=0;
        end
    endtask

    task automatic run_first_write_fault;
        reg [31:0] status;
        begin
            if(WB>1) begin
                reset_job(0);wait_partner=0;first_b_fault=1;feed=1;
                wr(4,3,0);
                status=1;
                while(status==1) read_word(8,0,status);
                if(status!==6 || pushed!=popped || n_aw!=1 || n_w!=1 || n_b!=1)
                    $fatal(1,"write error allowed another burst or did not drain");
                rd('h44,16);rd('h48,1);rd('h4c,1);
                @(negedge clk);feed=0;
                $display("PASS first BRESP SLVERR prevented follow-up bursts");
            end
        end
    endtask

    task automatic run_failed_read(input integer failing_beat);
        reg [31:0] status;
        begin
            reset_job(0); wait_partner=0; read_fault_beat=failing_beat; feed=1;
            wr(4,3,0);
            status=1;
            while(status==1) read_word(8,0,status);
            if(status!==6 || pushed!=popped || n_aw || n_w || n_b)
                $fatal(1,"input error did not drain or erroneously wrote result");
            if (split_span && failing_beat < act_span_beats && ar_beats>act_span_beats)
                $fatal(1,"activation fault allowed weight reads");
            rd('h44,0);rd('h48,0);rd('h4c,0);
            @(negedge clk); feed=0;
            $display("PASS failed input response beat=%0d with zero result writes", failing_beat);
        end
    endtask

    task automatic run_mmio;
        reg [31:0] status;
        integer i,row,tok;
        begin
            reset_job(0);wait_partner=0;
            wr('h3c,DEST+8,0); wr('h40,0,0); // Old mode ignores result descriptor.
            feed=1; wr(4,1,0);
            status=1;
            while(status==1) read_word(8,0,status);
            if(status!==2 || pushed!=popped || n_aw || n_w || n_b)
                $fatal(1,"legacy MMIO comparison unexpectedly wrote DDR");
            for(row=0;row<ROWS;row=row+1) for(tok=0;tok<BATCH;tok=tok+1) begin
                i=row*BATCH+tok;
                rd('h40000+64*row+8*tok,oracle[i][31:0]);
                rd('h40004+64*row+8*tok,oracle[i][63:32]);
            end
            rd('h44,0);rd('h48,0);rd('h4c,0);
            @(negedge clk); feed=0;
            $display("PASS legacy MMIO exact q40=%0d zero write traffic",WORDS);
        end
    endtask

    string vector_dir;
    integer jobs, parsed, seed=51269;
    initial begin
        if(!$value$plusargs("vectors=%s",vector_dir)) $fatal(1,"need +vectors");
        if($value$plusargs("seed=%d",seed)) noise=seed[15:0];
        jobs=$fopen({vector_dir,"/jobs.txt"},"r");
        if(!jobs) $fatal(1,"cannot open projection jobs");
        repeat(5) @(negedge clk); resetn=1;
        rd(0,32'h50464c31); rd(8,0); rd('h38,32'h444d4101);
        rd('h50,32'h50524701); rd('h54,20);
        rd('h58,FUSED_PRESENT ? 32'h46555301 : 32'd0); rd('h5c,0);
        if (!FUSED_PRESENT) wr('h5c,1,2);
        rd('h60,32'h53504e01); rd('h68,0); rd('h6c,DECODE_ONLY ? 32'h00040001 : 32'h00100008);
        case_id=0;
        parsed=$fscanf(jobs,"%d %d %d %h %d",BLOCKS,ROWS,BATCH,weight_source,operation);
        while(parsed==5) begin
            ACT=(34*BLOCKS+15)/16;
            act_span_beats=ACT*BATCH;
            N=act_span_beats+(operation==1 ? 261120 : (34*BLOCKS*ROWS+15)/16);
            LENGTH=N*16; WORDS=ROWS*BATCH; BYTES=WORDS*8; WB=(WORDS+1)/2;
            if(ROWS<1 || ROWS>4096 || BLOCKS<1 || BLOCKS>64 || BATCH<1 || BATCH>8)
                $fatal(1,"bad fixture geometry job %0d",case_id);
            $readmemh($sformatf("%s/%0d.input.hex",vector_dir,case_id),memory,0,N-1);
            $readmemh($sformatf("%s/%0d.q40.hex",vector_dir,case_id),oracle,0,WORDS-1);
            wr('h0c,BASE,0);wr('h10,LENGTH,0);wr('h14,ROWS,0);wr('h18,BATCH,0);
            wr('h3c,DEST,0);wr('h40,BYTES,0);
            wr('h64,weight_source,0);wr('h68,split_span,0);wr('h5c,operation,0);
            if(case_id==0) begin
                if (DECODE_ONLY) begin
                    wr('h54,BLOCKS,0);
                    wr('h18,2,0);wr('h10,LENGTH+16*ACT,0);wr('h40,16*ROWS,0);wr(4,3,2);
                    wr('h18,BATCH,0);
                    wr('h14,1025,0);wr('h10,16*(ACT+(34*BLOCKS*1025+15)/16),0);
                    wr('h40,8200,0);wr(4,3,2);
                    wr('h14,ROWS,0);wr('h40,BYTES,0);wr('h10,LENGTH,0);
                end
                wr('h54,0,0);wr(4,3,2);
                wr('h54,65,0);wr(4,3,2);
                wr('h54,32'h10000014,0);wr(4,3,2);
                wr('h54,BLOCKS,0);wr('h10,LENGTH+16,0);wr(4,3,2);
                wr('h10,LENGTH,0);wr('h3c,BASE,0);wr(4,3,2);
                wr('h3c,DEST,0);rd(8,0);
                if (split_span) begin
                    wr('h68,2,2);
                    wr('h64,BASE,0);wr(4,3,2);
                    wr('h64,32'h7ffffff0,0);wr(4,3,2);
                    wr('h64,weight_source+1,0);wr(4,3,2);
                    wr('h64,weight_source,0);
                    wr('h3c,weight_source,0);wr(4,3,2);
                    wr('h3c,weight_source-16,0);wr(4,3,2);
                    wr('h3c,DEST,0);
                end
                if(n_aw || n_w || ar_beats || m_axi_arvalid) $fatal(1,"invalid descriptors issued DMA");
            end
            wr('h54,BLOCKS,0);
            if (operation==1) begin
                wr('h14,639,0);wr(4,3,2);
                wr('h14,640,0);wr(4,1,2);
                if (case_id==1) run_failed_read(3);
            end
            run_job(0,1);
            if(case_id==0) begin
                run_job(1,0);
                run_first_write_fault();
                run_failed_read(3);
                if(split_span) run_failed_read(act_span_beats+3);
                run_job(0,0);
                run_mmio();
            end
            case_id=case_id+1;
            parsed=$fscanf(jobs,"%d %d %d %h %d",BLOCKS,ROWS,BATCH,weight_source,operation);
        end
        if(case_id==0 || parsed>0 || aw_stalls==0 || w_stalls==0 ||
           total_ar_stalls==0 || total_r_idle==0 || b_hold_cycles==0)
            $fatal(1,"missing workload or hostile scheduling coverage");
        $display("PASS mixed shape replay jobs=%0d without reset",case_id);
        $finish;
    end
    initial begin repeat(4000000) @(posedge clk); $fatal(1,"mixed-width simulation deadline"); end
endmodule
