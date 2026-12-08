`timescale 1ns/1ps
module lifecycle;
    reg clk=0, resetn=0, cmd_valid=0;
    always #2 clk=~clk;
    integer mode=0, fail_at=0;
    // PC1, decode position 6: canonical embedding for token 9079.
    wire cmd_ready, retire_valid, retire_fault, mem_valid, mem_ready, mem_write, rsp_valid, rsp_ready, rsp_error;
    wire [31:0] mem_addr, retire_read_bytes, retire_write_bytes;
    wire [127:0] mem_wdata, rsp_data;
    gemma_move_endpoint movement(.clk, .resetn, .cmd_valid,.cmd_ready,.cmd_op(8'd2),.cmd_layer(8'hff),
        .cmd_index(10'd1),.cmd_epoch(16'd1),.cmd_position(16'd6),.cmd_token_id(18'd9079),
        .cmd_src0(32'h10000000),.cmd_src1(32'd0),.cmd_dst(32'h20002000),
        .retire_valid,.retire_ready(1'b1),.retire_fault,.retire_read_bytes,.retire_write_bytes,
        .mem_valid,.mem_ready,.mem_write,.mem_addr,.mem_wdata,.rsp_valid,.rsp_ready,.rsp_error,.rsp_data);
    wire arvalid,rready, native_aw,native_w,native_bready, native_bvalid;
    wire [31:0] araddr,native_addr;
    wire [7:0] arlen;
    wire [127:0] native_data;
    wire [15:0] native_strb;
    reg rvalid=0,rlast=0;
    reg [127:0] rdata=0;
    wire awvalid,wvalid,wlast,bready;
    wire [31:0] awaddr;
    wire [7:0] awlen;
    wire [127:0] wdata;
    wire [15:0] wstrb;
    reg bvalid=0;reg [1:0] bresp=0;
    wire joint_ready;
    gemma_tensor_axi #(.READ_LINES(1)) transport(.clk,.reset(!resetn),.line_allowed(1'b1),.line_flush(retire_valid),
        .mem_valid,.mem_ready,.mem_write,.mem_addr,.mem_wdata,.rsp_valid,.rsp_ready,.rsp_error,.rsp_data,
        .m_axi_arvalid(arvalid),.m_axi_arready(1'b1),.m_axi_araddr(araddr),.m_axi_arlen(arlen),
        .m_axi_rvalid(rvalid),.m_axi_rready(rready),.m_axi_rdata(rdata),.m_axi_rresp(2'd0),.m_axi_rlast(rlast),
        .m_axi_awvalid(native_aw),.m_axi_awready(mode==0 || (joint_ready && native_w)),.m_axi_awaddr(native_addr),
        .m_axi_wvalid(native_w),.m_axi_wready(mode==0 || (joint_ready && native_aw)),.m_axi_wdata(native_data),
        .m_axi_wstrb(native_strb),.m_axi_bvalid(native_bvalid),.m_axi_bready(native_bready),.m_axi_bresp(bresp));
    wire ca,cw,cl,cb,ce,empty;
    wire [31:0] addr;wire [7:0] len;wire [127:0] data;wire [15:0] strb;
    // Preserve each local write's real B. For mode 1 force a drain immediately.
    // Mode 2 implements the proposed retire-only drain on this unmodified caller.
    gemma_write_coalescer2 coalescer(.clk,.reset(!resetn),.wr_valid(mode!=0 && native_aw && native_w),
        .wr_ready(joint_ready),.wr_addr(native_addr),.wr_data(native_data),.wr_strb(native_strb),
        .drain(mode==1 || retire_valid),.empty,.probe_tag(24'd0),.error(ce),.error_clear(1'b0),
        .m_axi_awvalid(ca),.m_axi_awready(1'b1),.m_axi_awaddr(addr),.m_axi_awlen(len),
        .m_axi_wvalid(cw),.m_axi_wready(1'b1),.m_axi_wdata(data),.m_axi_wstrb(strb),.m_axi_wlast(cl),
        .m_axi_bvalid(bvalid),.m_axi_bready(cb),.m_axi_bresp(bresp));
    assign awvalid=mode==0?native_aw:ca,awaddr=mode==0?native_addr:addr,awlen=mode==0?0:len;
    assign wvalid=mode==0?native_w:cw,wdata=mode==0?native_data:data,wstrb=mode==0?native_strb:strb;
    assign wlast=mode==0 || cl,bready=mode==0?native_bready:cb;
    assign native_bvalid=bvalid && (mode==0 || cb);
    integer cycle=0,start_tick,read_beats=0,reads=0,writes=0,aw=0,w=0,b=0,ar=0,r=0;
    integer reply_tick=-1,first_tick=-1;
    reg [31:0] read_addr;
    function automatic [127:0] read_word(input [31:0] a);
        read_word={a ^ 32'h34210000,a ^ 32'h567abcdf,a ^ 32'h87654321,a ^ 32'h12345678};
    endfunction
    always @(posedge clk) begin
        cycle=cycle+1;
        if(cmd_valid && cmd_ready) start_tick=cycle;
        if(mem_valid && mem_ready) begin
            if(mem_write)begin writes=writes+1;$display("demand w %0d",mem_addr);end
            else begin reads=reads+1;$display("demand r %0d",mem_addr);end
        end
        if(arvalid)begin
            if(read_beats!=0) $fatal(1,"overlapping AR");
            ar=ar+1;read_beats=arlen+1;read_addr=araddr;first_tick=cycle+24;
        end
        if(rvalid && rready)begin
            r=r+1;read_beats=read_beats-1;read_addr=read_addr+16;
            if(read_beats==0)begin rvalid<=0;rlast<=0;end
            else begin rdata<=read_word(read_addr);rlast<=read_beats==1;end
        end
        if(cycle+1==first_tick)begin rvalid<=1;rdata<=read_word(read_addr);rlast<=read_beats==1;end
        if(awvalid)begin
            if(awlen!=0 || awaddr!=(32'h20002000+16*aw))$fatal(1,"unexpected AW");
            aw=aw+1;
        end
        if(wvalid)begin
            if(wstrb!=16'hffff || !wlast || aw!=w+1)$fatal(1,"unexpected W");
            $display("payload %0d %032h",w,wdata);
            w=w+1;reply_tick=cycle+12;
        end
        if(cycle+1==reply_tick)begin bvalid<=1;bresp<=fail_at>0 && w==fail_at ? 2'd2:2'd0;end
        if(bvalid && bready)begin
            if(!native_bready)$fatal(1,"retired response before native ready");
            b=b+1;bvalid<=0;
        end
        if(retire_valid || cycle==5000)begin
            if(mode==2)begin
                if(retire_valid || writes!=1 || aw!=0 || b!=0 || empty)$fatal(1,"unexpected drain-only outcome");
            end else begin
                if(!retire_valid || retire_fault!=(fail_at!=0) || writes!=(fail_at==0?160:fail_at) ||
                    b!=writes || retire_write_bytes!=(writes-(fail_at!=0))*16)$fatal(1,"retirement/count mismatch");
            end
            $display("RESULT mode=%0d fault_at=%0d completed=%0d cycles=%0d reads=%0d writes=%0d ar=%0d r=%0d aw=%0d w=%0d b=%0d fault=%0d confirmed_write_bytes=%0d sticky=%0d",
                mode,fail_at,retire_valid,cycle-start_tick,reads,writes,ar,r,aw,w,b,retire_fault,retire_write_bytes,ce);
            $finish;
        end
    end
    initial begin
        if(!$value$plusargs("mode=%d",mode) || !$value$plusargs("fail=%d",fail_at))$fatal(1,"arguments");
        repeat(3)@(negedge clk);resetn=1;
        @(negedge clk);cmd_valid=1;@(negedge clk);cmd_valid=0;
    end
endmodule
