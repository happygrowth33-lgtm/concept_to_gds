`timescale 1ns/1ps
module visibility_tb;
    bit clk=0,resetn=0,begin_valid=0,token_valid=0;
    always #4 clk=~clk;
    reg [31:0] scratch=32'h20000000,token_id=2,rom_floor;
    wire [223:0] begin_bases={32'h40000000,32'h38000000,32'h30000000,scratch,32'h10000000,32'h09000000,32'h01000000};
    reg [15:0] epoch=1;
    wire begin_ready,token_ready,cmd_valid,cmd_ready,retire_valid,retire_ready,retire_fault;
    wire [15:0] cmd_epoch,cmd_position,retire_epoch,retire_position;
    wire [9:0] cmd_index,retire_index;
    wire [17:0] cmd_token_id;
    wire [7:0] cmd_op,cmd_layer;
    wire [31:0] cmd_src0,cmd_src1,cmd_dst,retire_read_bytes,retire_write_bytes,issued_commands,retired_commands;
    wire result_valid,result_is_begin,result_has_token;
    wire [1:0] result_status;
    wire contained,mem_valid,mem_ready,mem_write,rsp_valid,rsp_ready,rsp_error;
    wire [31:0] mem_addr;
    wire [127:0] mem_wdata,rsp_data;
    gemma_decoder scheduler(.clk,.resetn,.begin_valid,.begin_ready,.begin_epoch(epoch),.begin_bases,
      .token_valid,.token_ready,.token_epoch(epoch),.token_position(16'd0),.token_id,.token_gather(1'b0),
      .cmd_valid,.cmd_ready(cmd_ready && cmd_op<=2),.cmd_epoch,.cmd_position,.cmd_index,.cmd_token_id,.cmd_op,.cmd_layer,.cmd_src0,.cmd_src1,.cmd_dst,
      .retire_valid,.retire_ready,.retire_quiescent(1'b1),.retire_fault,.retire_epoch,.retire_position,.retire_index,
      .retire_read_bytes,.retire_write_bytes,.retire_token_id(32'd0),.result_valid,.result_ready(1'b1),
      .result_is_begin,.result_has_token,.result_status,.issued_commands,.retired_commands,
      .line_probe_addr(mem_addr),.line_contained(contained));
    gemma_move_endpoint move(.clk,.resetn,.cmd_valid(cmd_valid && cmd_op<=2),.cmd_ready,.cmd_op,.cmd_layer,.cmd_index,.cmd_epoch,.cmd_position,.cmd_token_id,
      .cmd_src0,.cmd_src1,.cmd_dst,.retire_valid,.retire_ready,.retire_fault,.retire_index,.retire_epoch,.retire_position,
      .retire_read_bytes,.retire_write_bytes,.mem_valid,.mem_ready,.mem_write,.mem_addr,.mem_wdata,.rsp_valid,.rsp_ready,.rsp_error,.rsp_data);
    wire ar,rr,aw,w,br,awlast;
    wire [31:0] a,d;
    wire [7:0] n,dn;
    wire [2:0] sz,dsz;
    wire [1:0] burst,dburst;
    wire [127:0] data;
    wire [15:0] strb;
    int mode=0,fail_at=0;
    wire sa,sw,sb;wire [1:0] sresp;
    reg bvalid=0;reg [1:0] bresp=0;
    reg [127:0] weights[0:63],oracle[0:159],ddr[0:159],committed_shadow[0:159];
    reg aw_seen=0,w_seen=0;
    int cyc=0,rleft=0,rword=0,rdue=0,bdue=0,attempts=0,committed=0,local_w=0;
    reg [31:0] wdaddr;reg [127:0] wd;
    wire dar=resetn && rleft==0,rv=rleft!=0 && cyc>=rdue;
    wire daw=resetn && !aw_seen && !bdue && !bvalid,dw=resetn && !w_seen && !bdue && !bvalid;
    gemma_tensor_axi #(.READ_LINES(1)) tensor(.clk,.reset(!resetn),.line_allowed(contained),
      .line_flush(!(cmd_op==1 || cmd_op==2) || retire_valid || !retire_ready),
      .mem_valid,.mem_ready,.mem_write,.mem_addr,.mem_wdata,.rsp_valid,.rsp_ready,.rsp_error,.rsp_data,
      .m_axi_arvalid(ar),.m_axi_arready(dar),.m_axi_araddr(a),.m_axi_arlen(n),.m_axi_arsize(sz),.m_axi_arburst(burst),
      .m_axi_rvalid(rv),.m_axi_rready(rr),.m_axi_rdata(weights[rword]),.m_axi_rresp(2'b0),.m_axi_rlast(rleft==1),
      .m_axi_awvalid(aw),.m_axi_awready(mode==1 ? sa:daw),.m_axi_awaddr(d),.m_axi_awlen(dn),.m_axi_awsize(dsz),.m_axi_awburst(dburst),
      .m_axi_wvalid(w),.m_axi_wready(mode==1 ? sw:dw),.m_axi_wdata(data),.m_axi_wstrb(strb),.m_axi_wlast(awlast),
      .m_axi_bvalid(mode==1 ? sb:bvalid),.m_axi_bready(br),.m_axi_bresp(mode==1 ? sresp:bresp));
    common_scratch_aperture private_target(.clk,.resetn,.base(scratch),.arvalid(1'b0),.araddr(32'd0),
      .arlen(8'd0),.arsize(3'd4),.arburst(2'd1),.rready(1'b0),
      .awvalid(mode==1 && aw),.awready(sa),.awaddr(d),.awlen(dn),.awsize(dsz),.awburst(dburst),
      .wvalid(mode==1 && w),.wready(sw),.wdata(data),.wstrb(strb),.wlast(awlast),.bvalid(sb),.bready(br),.bresp(sresp));
    always @(posedge clk) if(resetn) begin
        cyc<=cyc+1;
        if(cyc>20000) $fatal(1,"cycle bound");
        if(ar && dar) begin
            if(a<rom_floor || a+16*(int'(n)+1)>rom_floor+1024 || sz!=4 || burst!=1) $fatal(1,"AR");
            rleft<=n+1;rword<=(a-rom_floor)/16;rdue<=cyc+24;
        end
        if(rv && rr) begin rleft<=rleft-1;rword<=rword+1;end
        if(mode==1 && w && sw) begin
            if(data!==oracle[local_w] || strb!=65535 || !awlast) $fatal(1,"local write %d",local_w);
            local_w<=local_w+1;
        end
        if(mode!=1 && aw && daw) begin
            if(dn!=0 || dburst!=1 || dsz!=4) $fatal(1,"write geometry");
            aw_seen<=1;wdaddr<=d;
        end
        if(mode!=1 && w && dw) begin
            if(strb!=65535 || !awlast) $fatal(1,"write strobe");
            w_seen<=1;wd<=data;
        end
        if(mode!=1 && (aw_seen || aw && daw) && (w_seen || w && dw) && !bdue && !bvalid) begin
            bdue<=cyc+12;attempts<=attempts+1;
        end
        if(bdue!=0 && cyc+1==bdue) begin
            if(wdaddr!=scratch+'h2000+16*(attempts-1) || wd!==oracle[attempts-1]) $fatal(1,"DDR write byte oracle");
            bvalid<=1;bresp<=attempts==fail_at ? 2:0;bdue<=0;
            if(attempts!=fail_at) begin ddr[attempts-1]<=wd;committed<=committed+1;end
        end
        if(bvalid && br) begin
            // Strict write-through reference: populate the shadow only on a real DDR OKAY.
            // This is an observation on the original scalar bus, with no path to AW/W/B ready.
            if(mode==2 && bresp==0) committed_shadow[(wdaddr-scratch-'h2000)>>4]<=wd;
            bvalid<=0;aw_seen<=0;w_seen<=0;end
    end
    task automatic start_epoch;
       @(negedge clk);begin_valid=1;
       do @(posedge clk);while(!begin_ready);
       @(negedge clk);begin_valid=0;
       do @(posedge clk);while(!result_valid);
       if(result_status!=0 || !result_is_begin) $fatal(1,"BEGIN");
    endtask
    task automatic token;
       @(negedge clk);token_valid=1;
       do @(posedge clk);while(!token_ready);
       @(negedge clk);token_valid=0;
    endtask
    initial begin
        int start,elapsed,rb,wb,next_pc,observed_words,should_fail;
        $readmemh("read.hex",weights);$readmemh("expected.hex",oracle);
        if(!$value$plusargs("token=%d",token_id) || !$value$plusargs("floor=%h",rom_floor) ||
           !$value$plusargs("mode=%d",mode) || !$value$plusargs("fail=%d",fail_at) ||
           !$value$plusargs("scratch=%h",scratch)) $fatal(1,"args");
        for(int j=0;j<160;j++) begin ddr[j]=~oracle[j];committed_shadow[j]=~oracle[j];end
        repeat(5) @(negedge clk);resetn=1;
        start_epoch();token();
        do @(posedge clk);while(!(cmd_valid && cmd_op==2 && cmd_ready));
        start=cyc;
        do @(posedge clk);while(!(retire_valid && retire_ready && retire_index==1));
        elapsed=cyc-start;rb=retire_read_bytes;wb=retire_write_bytes;
        should_fail=(mode!=1 && fail_at!=0);
        if(retire_fault!=should_fail || wb!=(should_fail ? (fail_at-1)*16:2560)) $fatal(1,"wrong embedding completion");
        if(should_fail) begin
           do @(posedge clk);while(!result_valid);
           if(result_status!=2 || result_is_begin || result_has_token) $fatal(1,"scheduler fault missing");
           next_pc=-1;
           token();do @(posedge clk);while(!result_valid);
           if(result_status!=1) $fatal(1,"epoch survived");
           @(negedge clk);epoch=2;scratch+=32'h10000;
           start_epoch();
        end else begin
           do @(posedge clk);while(!cmd_valid);
           if(cmd_index!=2 || cmd_op!=3) $fatal(1,"consumer admission");
           next_pc=cmd_index;
        end
        observed_words=0;
        for(int j=0;j<160;j++) begin
           if(mode==2 && committed_shadow[j]!==ddr[j]) $fatal(1,"write-through mirror mismatch");
           if(ddr[j]===oracle[j]) observed_words++;
           else if(ddr[j]!==~oracle[j]) $fatal(1,"partial mutation");
        end
        if(observed_words!=committed || committed!=(mode==1 ? 0 : should_fail ? fail_at-1:160)) $fatal(1,"DDR prefix");
        $display("RESULT mode=%0d fail=%0d token=%0d op2_cycles=%0d read_bytes=%0d write_bytes=%0d ddr_attempts=%0d ddr_commits=%0d sram_commits=%0d next_pc=%0d fault_path_rebound=%0d",mode,fail_at,token_id,elapsed,rb,wb,attempts,committed,local_w,next_pc,should_fail);
        $finish;
    end
endmodule
