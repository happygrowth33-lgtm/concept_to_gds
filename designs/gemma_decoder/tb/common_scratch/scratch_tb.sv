`timescale 1ns/1ps
module scratch_tb;
    localparam BASE=32'h20000000, MATRIX=32'h010d4800;
    bit clk=0,resetn=0,head_owner=0,flush=0,cmd=0,mem_valid=0,mem_write=0;
    always #4 clk=~clk;
    logic [31:0] mem_addr;
    logic [127:0] mem_wdata;
    wire mem_ready,rsp_valid,rsp_error;
    wire [127:0] rsp_data;
    wire lar,law,lw,lr,lb,lrdy,lawr,lwr,lrv,lbv;
    wire [31:0] la,ld;
    wire [7:0] ln,ldn;
    wire [2:0] lsz,ldsz;
    wire [1:0] lbr,ldbr,srr,sbr;
    wire [127:0] lwd,srd;
    wire [15:0] lst;
    wire llast,srl;
    gemma_tensor_axi #(.READ_LINES(1)) tensor(
      .clk,.reset(!resetn),.line_allowed(1'b1),.line_flush(flush),
      .mem_valid,.mem_ready,.mem_write,.mem_addr,.mem_wdata,.rsp_ready(1'b1),.rsp_valid,.rsp_data,.rsp_error,
      .m_axi_arvalid(lar),.m_axi_arready(lrdy),.m_axi_araddr(la),.m_axi_arlen(ln),.m_axi_arsize(lsz),.m_axi_arburst(lbr),
      .m_axi_rvalid(lrv),.m_axi_rready(lr),.m_axi_rdata(srd),.m_axi_rresp(srr),.m_axi_rlast(srl),
      .m_axi_awvalid(law),.m_axi_awready(lawr),.m_axi_awaddr(ld),.m_axi_awlen(ldn),.m_axi_awsize(ldsz),.m_axi_awburst(ldbr),
      .m_axi_wvalid(lw),.m_axi_wready(lwr),.m_axi_wdata(lwd),.m_axi_wstrb(lst),.m_axi_wlast(llast),
      .m_axi_bvalid(lbv),.m_axi_bready(lb),.m_axi_bresp(sbr));
    wire [3:0] har,hrdy,hrv,hrr,hrl;
    wire [127:0] ha,hwd;
    wire [31:0] hn,hd,bytes_r,bytes_w;
    wire [11:0] hsz;
    wire [7:0] hbr,hdn,hresp;
    wire [2:0] hdsz;
    wire [1:0] hdbr;
    wire [15:0] hst;
    wire [511:0] hrd;
    wire haw,hw,hwl,hb,retired,fault,cmd_ready;
    wire sa,saw,sw,sr,sb;
    int inject=0;
    gemma_resident_head head(.clk,.resetn,.cmd_valid(cmd),.cmd_ready,.cmd_op(8'd16),
      .cmd_index(10'd5),.cmd_epoch(16'd1),.cmd_position(16'd6),.cmd_width(32'd640),.cmd_rows(32'd1024),
      .cmd_src0(BASE+'h3000),.cmd_src1(MATRIX),.cmd_src2(32'b0),.cmd_dst(BASE+'h4000),
      .retire_valid(retired),.retire_ready(1'b1),.retire_fault(fault),.retire_read_bytes(bytes_r),.retire_write_bytes(bytes_w),
      .araddr(ha),.arlen(hn),.arsize(hsz),.arburst(hbr),.arvalid(har),.arready(hrdy),
      .rready(hrr),.rvalid(hrv),.rdata(hrd),.rlast(hrl),.rresp(hresp),
      .awaddr(hd),.awlen(hdn),.awsize(hdsz),.awburst(hdbr),.awvalid(haw),.awready(head_owner && saw),
      .wvalid(hw),.wready(head_owner && sw),.wdata(hwd),.wstrb(hst),.wlast(hwl),
      .bvalid(head_owner && sb),.bready(hb),.bresp(inject==2 ? 2'b10:sbr));
    wire head_ar_scratch=ha[31:0]>=BASE && ha[31:0]<BASE+65536;
    assign lrdy=!head_owner && sa;
    assign lawr=!head_owner && saw;
    assign lwr=!head_owner && sw;
    assign lrv=!head_owner && sr;
    assign lbv=!head_owner && sb;
    common_scratch_aperture target(.clk,.resetn,.base(BASE),
      .arvalid(head_owner ? har[0] && head_ar_scratch : lar),.arready(sa),
      .araddr(head_owner ? ha[31:0]:la),.arlen(head_owner ? hn[7:0]:ln),
      .arsize(head_owner ? hsz[2:0]:lsz),.arburst(head_owner ? hbr[1:0]:lbr),
      .rvalid(sr),.rready(head_owner ? hrr[0]:lr),.rdata(srd),.rlast(srl),.rresp(srr),
      .awvalid(head_owner ? haw:law),.awready(saw),.awaddr(head_owner ? hd:ld),.awlen(head_owner ? hdn:ldn),
      .awsize(head_owner ? hdsz:ldsz),.awburst(head_owner ? hdbr:ldbr),
      .wvalid(head_owner ? hw:lw),.wready(sw),.wdata(head_owner ? hwd:lwd),.wstrb(head_owner ? hst:lst),.wlast(head_owner ? hwl:llast),
      .bvalid(sb),.bready(head_owner ? hb:lb),.bresp(sbr));
    logic [127:0] weights[0:43519],activation[0:42],oracle[0:255];
    int indices[0:4095],count;
    int cyc=0,weight_beats=0,sar=0,saw_count=0,sw_count=0,sb_count=0;
    int lane_beats[4];
    int local_ar_count=0,latency[3][64];
    for(genvar p=0;p<4;p++) begin : ddr
      int left=0,wordaddr=0;
      wire route_scratch=p==0 && head_ar_scratch;
      wire scratch_r=p==0 && sr;
      assign hrdy[p]=head_owner && (route_scratch ? sa:left==0 && cyc%7!=2);
      assign hrv[p]=head_owner && (scratch_r || left!=0);
      assign hrl[p]=scratch_r ? srl : left==1;
      assign hresp[2*p+:2]=scratch_r ? (inject==1 ? 2'b10:srr):0;
      assign hrd[128*p+:128]=scratch_r ? srd : weights[wordaddr];
      always @(posedge clk) if(resetn) begin
        if(scratch_r && left!=0) $fatal(1,"unordered responses");
        if(har[p] && hrdy[p] && !route_scratch) begin
          if(ha[32*p+:32]<MATRIX || ha[32*p+:32]+16*(1+int'(hn[8*p+:8]))>MATRIX+696320 ||
             hsz[3*p+:3]!=4 || hbr[2*p+:2]!=1 || ha[32*p+:4]!=0) $fatal(1,"unexpected external read");
          wordaddr<=(ha[32*p+:32]-MATRIX)>>4;left<=1+int'(hn[8*p+:8]);
        end
        if(left!=0 && hrr[p]) begin left<=left-1;wordaddr<=wordaddr+1;lane_beats[p]<=lane_beats[p]+1;end
      end
    end
    always @(posedge clk) if(resetn) begin
      cyc<=cyc+1;
      if(lar && lrdy) local_ar_count<=local_ar_count+1;
      if(cyc>300000) $fatal(1,"timeout");
      if(head_owner && har[0] && hrdy[0] && head_ar_scratch) sar<=sar+1;
      if(head_owner && haw && saw) begin
          if(hd!=BASE+'h4000+256*saw_count || hdn!=15) $fatal(1,"head destination");
          saw_count<=saw_count+1;
      end
      if(head_owner && hw && sw) begin
          if(hwd!==oracle[sw_count] || hst!=16'hffff || hwl!=(sw_count%16==15)) $fatal(1,"A53 write %0d",sw_count);
          sw_count<=sw_count+1;
      end
      if(head_owner && sb && hb) sb_count<=sb_count+1;
    end
    task automatic local_word(input bit wr,input int address,input logic [127:0] data);
        int start,ars,kind;
        @(negedge clk); mem_valid=1; mem_write=wr;mem_addr=address;mem_wdata=data;
        do @(posedge clk); while(!mem_ready);
        start=cyc;ars=local_ar_count;
        @(negedge clk); mem_valid=0;
        do @(posedge clk); while(!rsp_valid);
        kind=wr ? 0 : (local_ar_count!=ars ? 1 : 2);
        if(cyc-start>=64) $fatal(1,"latency bin");
        latency[kind][cyc-start]++;
        if(rsp_error || (!wr && rsp_data!==data)) $fatal(1,"local oracle %x",address);
    endtask
    initial begin
      int fd,idx=0,q=0;
      $readmemh("weights.hex",weights);
      $readmemh("act.hex",activation);
      $readmemh("output.hex",oracle);
      fd=$fopen("consumers.txt","r");
      while($fscanf(fd,"%d %d",q,idx)==2) begin indices[count]=q*256+idx;count++;end
      $fclose(fd);
      if(count==0 || count>4096) $fatal(1,"consumer fixture");
      void'($value$plusargs("inject=%d",inject));
      repeat(4) @(negedge clk); resetn=1;
      for(int i=0;i<43;i++) local_word(1,BASE+'h3000+16*i,activation[i]);
      @(negedge clk); flush=1;head_owner=1;cmd=1;
      do @(posedge clk); while(!cmd_ready);
      @(negedge clk);cmd=0;flush=0;
      do @(posedge clk); while(!retired);
      if(fault!=(inject!=0)) $fatal(1,"retire fault");
      if(inject==0 && (bytes_r!=697008 || bytes_w!=4096 || sar!=3 || saw_count!=16 || sw_count!=256 || sb_count!=16))
          $fatal(1,"unexpected successful traffic");
      if(inject==1 && (sw_count!=0 || saw_count!=0 || sb_count!=0)) $fatal(1,"writes after read fault");
      if(inject==2 && (sw_count!=16 || saw_count!=1 || sb_count!=1)) $fatal(1,"writes after B fault");
      if(inject==0) begin
          for(int p=0;p<4;p++) if(lane_beats[p]!=10880) $fatal(1,"weight shard");
          @(negedge clk);head_owner=0;
          for(int i=0;i<count;i++) begin
              if(i==0 || indices[i]/256!=indices[i-1]/256) begin
                  @(negedge clk);flush=1;@(negedge clk);flush=0;
              end
              idx=indices[i]%256;local_word(0,BASE+'h4000+16*idx,oracle[idx]);
          end
      end
      if(inject==0) for(int k=0;k<3;k++) for(int c=0;c<64;c++)
          if(latency[k][c]!=0) $display("LATENCY kind=%0d accepted_to_accepted_cycles=%0d count=%0d",k,c,latency[k][c]);
      $display("PASS inject=%0d fault=%0d local_W=43 head_scratch_AR=%0d head_AW=%0d head_W=%0d head_B=%0d weight_R=%0d head_Rbytes=%0d head_Wbytes=%0d local_consumer_demands=%0d",inject,fault,sar,saw_count,sw_count,sb_count,lane_beats[0]+lane_beats[1]+lane_beats[2]+lane_beats[3],bytes_r,bytes_w,inject==0 ? count:0);
      $finish;
    end
endmodule
