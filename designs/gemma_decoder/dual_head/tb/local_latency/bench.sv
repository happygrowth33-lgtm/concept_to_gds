`timescale 1ps/1ps
module bench;
    reg clk=0,fast_clk=0,resetn=0;
`ifdef NBA_CLOCKS
    always #4000 clk<=~clk;
`else
    always #4000 clk=~clk;
`endif
    integer dual,phase;
    initial begin
        if(!$value$plusargs("dual=%d",dual) || !$value$plusargs("phase=%d",phase)) $fatal;
`ifdef NBA_CLOCKS
        #(4000+phase) fast_clk<=1;
        forever #2500 fast_clk<=~fast_clk;
`else
        #(4000+phase) fast_clk=1;
        forever #2500 fast_clk=~fast_clk;
`endif
    end
    wire hp_clk=dual?fast_clk:clk;
    reg line_flush=0,mem_valid=0,mem_write=0;
    reg [31:0] mem_addr=0;
    reg [127:0] mem_wdata=0;
    wire mem_ready,rsp_valid,rsp_error;
    wire [127:0] rsp_data;
    wire [44:0] sa,swaddr,fa,fwaddr;
    wire [144:0] sw,fw;
    wire [130:0] sr,fr;
    wire [1:0] sb,fb;
    wire sarv,sawv,swv,srr,sbr,sarr,sawr,swr,srv,sbv;
    wire farv,fawv,fwv,frr,fbr;
    wire carr,cawr,cwr,crv,cbv;
    wire [130:0] cr;
    wire [1:0] cb;
    wire [44:0] ca,caw;
    wire [144:0] cw;
    wire carv,cawv,cwv,crr,cbr;
    reg rv=0,bv=0;
    reg [130:0] r=0;
    wire [1:0] b=0;
    assign {fa,fwaddr,fw,farv,fawv,fwv,frr,fbr}=dual?
           {ca,caw,cw,carv,cawv,cwv,crr,cbr}:{sa,swaddr,sw,sarv,sawv,swv,srr,sbr};
    assign {sarr,sawr,swr,srv,sbv,sr,sb}=dual?
           {carr,cawr,cwr,crv,cbv,cr,cb}:{3'b111,rv,bv,r,b};
    gemma_tensor_axi #(.READ_LINES(1)) tensor(
        .clk(clk),.reset(!resetn),.line_allowed(1'b1),.line_flush(line_flush),.mem_valid(mem_valid),
        .mem_ready(mem_ready),.mem_write(mem_write),.mem_addr(mem_addr),.mem_wdata(mem_wdata),
        .rsp_valid(rsp_valid),.rsp_ready(1'b1),.rsp_error(rsp_error),.rsp_data(rsp_data),
        .m_axi_araddr(sa[44:13]),.m_axi_arlen(sa[12:5]),.m_axi_arsize(sa[4:2]),.m_axi_arburst(sa[1:0]),
        .m_axi_awaddr(swaddr[44:13]),.m_axi_awlen(swaddr[12:5]),.m_axi_awsize(swaddr[4:2]),.m_axi_awburst(swaddr[1:0]),
        .m_axi_wdata(sw[144:17]),.m_axi_wstrb(sw[16:1]),.m_axi_wlast(sw[0]),
        .m_axi_arvalid(sarv),.m_axi_arready(sarr),.m_axi_awvalid(sawv),.m_axi_awready(sawr),
        .m_axi_wvalid(swv),.m_axi_wready(swr),.m_axi_rvalid(srv),.m_axi_rready(srr),
        .m_axi_rdata(sr[130:3]),.m_axi_rresp(sr[2:1]),.m_axi_rlast(sr[0]),.m_axi_bvalid(sbv),.m_axi_bready(sbr),.m_axi_bresp(sb)
    );
    gemma_hp_lane_cdc #(.HAS_SLOW(1)) fabric(
        .clk(clk),.resetn(resetn),.head_clk(hp_clk),.head_resetn(resetn),.head_owner(1'b0),
        .s_ar(sa),.s_aw(swaddr),.s_w(sw),.s_arv(sarv&&dual),.s_awv(sawv&&dual),.s_wv(swv&&dual),.s_rr(srr),.s_br(sbr),
        .s_arr(carr),.s_awr(cawr),.s_wr(cwr),.s_rv(crv),.s_bv(cbv),.s_r(cr),.s_b(cb),
        .h_ar(45'd0),.h_aw(45'd0),.h_w(145'd0),.h_arv(1'b0),.h_awv(1'b0),.h_wv(1'b0),.h_rr(1'b0),.h_br(1'b0),
        .ar(ca),.aw(caw),.w(cw),.arv(carv),.awv(cawv),.wv(cwv),.rr(crr),.br(cbr),
        .arr(1'b1),.awr(1'b1),.wr(1'b1),.rv(rv&&dual),.bv(bv&&dual),.r(r),.b(b)
    );
    integer pc,op,is_write,length,seq=0,old_pc=-1,dfile,buslog,logfile,n;
    reg [31:0] address,busaddr;
    reg [127:0] expect_word,read_stream[0:2063];
    integer phys_i=0,slow_i=0,remain=0,slow_n=0,fast_n=0,stalls=0;
    integer seen_ar,seen_aw,seen_w;
    time demand,local_req,external_req,first_ext,last_ext,first_local,last_local,reply,b_due,r_due;
    time accepted_aw,accepted_w;
    reg bpending=0;
    // The source may assert VALID between edges. It holds payload and framing until handshake.
    always @(negedge hp_clk) begin
        rv=remain>0 && $time+(dual?2500:4000)>=r_due;
        if(rv) r={read_stream[phys_i],2'b00,remain==1};
        bv=bpending && $time+(dual?2500:4000)>=b_due;
    end
    always @(posedge hp_clk) if(resetn) begin
        if(farv) begin
            if(is_write || length!=16 || seen_ar || fa!=={busaddr,8'd15,3'd4,2'd1}) $fatal(1,"AR mismatch %0d",seq);
            $fdisplay(buslog,"AR,%0d,%08h,%0d",seq,fa[44:13],fa[12:5]+1);
            seen_ar=1;external_req=$time;remain=16;r_due=$time+192000;
        end
        if(fawv) begin
            if(!is_write || seen_aw || fwaddr!=={busaddr,8'd0,3'd4,2'd1}) $fatal(1,"AW mismatch");
            $fdisplay(buslog,"AW,%0d,%08h,%0d",seq,fwaddr[44:13],fwaddr[12:5]+1);
            seen_aw=1;accepted_aw=$time;
        end
        if(fwv) begin
            if(!is_write || seen_w || fw!=={expect_word,16'hffff,1'b1}) $fatal(1,"W mismatch");
            $fdisplay(buslog,"W,%0d,%032h,%04h,%0d",seq,fw[144:17],fw[16:1],fw[0]);
            seen_w=1;accepted_w=$time;
        end
        if((fawv || fwv) && seen_aw && seen_w) begin
            external_req=accepted_aw>accepted_w?accepted_aw:accepted_w;
            b_due=external_req+96000;bpending=1;
        end
        if(rv && !frr) stalls=stalls+1;
        if(rv && frr) begin
            if(remain<1 || $time<r_due || r[0]!=(remain==1)) $fatal(1,"R framing/delay mismatch");
            $fdisplay(buslog,"R,%0d,%032h,%0d,%0d",seq,r[130:3],r[2:1],r[0]);
            if(fast_n==0) first_ext=$time;
            last_ext=$time;phys_i=phys_i+1;fast_n=fast_n+1;remain=remain-1;
        end
        if(bv && fbr) begin
            if(!bpending || $time<b_due) $fatal(1,"unsolicited B");
            $fdisplay(buslog,"B,%0d,%0d",seq,b);
            first_ext=$time;last_ext=$time;bpending=0;fast_n=fast_n+1;
        end
    end
    always @(posedge clk) if(resetn) begin
        if((sarv && sarr) || (sawv && sawr) || (swv && swr)) local_req=$time;
        if(srv && srr) begin
            if(sr!=={read_stream[slow_i],2'b00,slow_n==15}) $fatal(1,"slow R data/framing %0d",seq);
            if(!slow_n) first_local=$time;
            last_local=$time;slow_i=slow_i+1;slow_n=slow_n+1;
        end
        if(sbv && sbr) begin
            if(sb!=0) $fatal;
            first_local=$time;last_local=$time;slow_n=slow_n+1;
        end
    end
    initial begin
        $readmemh("read.hex",read_stream);
        dfile=$fopen("demands.txt","r");logfile=$fopen("events.csv","w");
        buslog=$fopen("bus.csv","w");
        if(!dfile || !logfile || !buslog) $fatal;
        $fdisplay(logfile,"seq,pc,op,kind,addr,demand_ps,local_req_ps,external_req_ps,first_external_ps,last_external_ps,first_local_ps,last_local_ps,reply_ps,r_stall_edges");
        repeat(8) @(negedge clk);resetn=1;
        while(!$feof(dfile)) begin
            n=$fscanf(dfile,"%d %d %d %h %d %h %h\n",pc,op,is_write,address,length,busaddr,expect_word);
            if(n!=7) $fatal(1,"bad trace");
            if(pc!=old_pc) begin
                line_flush=1;@(negedge clk);line_flush=0;old_pc=pc;
            end
            local_req=0;external_req=0;first_ext=0;last_ext=0;first_local=0;last_local=0;
            seen_ar=0;seen_aw=0;seen_w=0;fast_n=0;slow_n=0;stalls=0;
            mem_valid=1;mem_write=is_write;mem_addr=address;mem_wdata=expect_word;
            @(posedge clk);
            if(!mem_ready) $fatal(1,"overlap %0d",seq);
            demand=$time;
            @(negedge clk);mem_valid=0;
            while(!rsp_valid) @(negedge clk);
            @(posedge clk);reply=$time;
            if(rsp_error || (!is_write && rsp_data!==expect_word)) $fatal(1,"local response mismatch %0d",seq);
            @(negedge clk);
            if(seen_ar!=(length==16) || seen_aw!=is_write || seen_w!=is_write ||
               fast_n!=length || slow_n!=length || remain || bpending) $fatal(1,"transaction totals %0d",seq);
            $fdisplay(logfile,"%0d,%0d,%0d,%0d,%08h,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d",
                seq,pc,op,length,address,demand,local_req,external_req,first_ext,last_ext,first_local,last_local,reply,stalls);
            seq=seq+1;
        end
        if(seq!=3158 || phys_i!=2064 || slow_i!=2064) $fatal;
        $fclose(logfile);$fclose(buslog);$display("PASS %0d demands %0d R beats",seq,phys_i);$finish;
    end
    initial begin #1000000000;$fatal(1,"timeout");end
endmodule
