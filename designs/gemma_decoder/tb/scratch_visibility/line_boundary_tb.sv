`timescale 1ns/1ps
module line_boundary_tb;
    bit clk=0, resetn=0, begin_valid=0,token_valid=0,retire_valid=0,mem_valid=0;
    always #4 clk=~clk;
    logic [31:0] base,probe;
    wire [31:0] end_prefix=base+32'h10000;
    wire begin_ready,token_ready,cmd_valid,retire_ready,result_valid,line_contained;
    wire [9:0] cmd_index;
    wire [223:0] bases={32'h40000000,32'h38000000,32'h30000000,base,32'h10000000,32'h09000000,32'h01000000};
    gemma_decoder scheduler(.clk,.resetn,.line_probe_addr(probe),.line_contained,
        .begin_valid,.begin_ready,.begin_epoch(16'd1),.begin_bases(bases),
        .token_valid,.token_ready,.token_epoch(16'd1),.token_position(16'd0),.token_id(32'd2),.token_gather(1'b0),
        .cmd_valid,.cmd_ready(1'b1),.cmd_index,.retire_valid,.retire_ready,.retire_quiescent(1'b1),.retire_fault(1'b0),
        .retire_epoch(16'd1),.retire_position(16'd0),.retire_index(10'd0),.retire_read_bytes(32'd0),
        .retire_write_bytes(32'd0),.retire_token_id(32'd0),.result_valid,.result_ready(1'b1));
    wire [31:0] line_first={probe[31:8],8'h00},line_last={probe[31:8],8'hff};
    wire touches_prefix=line_first<end_prefix && line_last>=base;
    wire within_prefix=line_first>=base && line_last<end_prefix;
    // Additional classification for a split backend. Preserve all original arena checks.
    wire one_owner=!touches_prefix || within_prefix;
    wire permit=line_contained && one_owner;
    wire mem_ready,rsp_valid,arvalid,rready;
    wire [31:0] araddr;
    wire [7:0] arlen;
    int left=0,checks=0;
    gemma_tensor_axi #(.READ_LINES(1)) axi(.clk,.reset(!resetn),.line_allowed(permit),.line_flush(1'b0),
        .mem_valid,.mem_ready,.mem_write(1'b0),.mem_addr(probe),.mem_wdata(128'd0),
        .rsp_valid,.rsp_ready(1'b1),.m_axi_arvalid(arvalid),.m_axi_arready(1'b1),.m_axi_araddr(araddr),.m_axi_arlen(arlen),
        .m_axi_rvalid(left!=0),.m_axi_rready(rready),.m_axi_rdata(128'd0),.m_axi_rresp(2'b0),.m_axi_rlast(left==1),
        .m_axi_awready(1'b0),.m_axi_wready(1'b0),.m_axi_bvalid(1'b0),.m_axi_bresp(2'b00));
    always @(posedge clk) begin
        if(arvalid) left<=int'(arlen)+1;
        else if(left && rready) left<=left-1;
    end
    task automatic check(input [31:0] a,input bit whole,split);
        @(negedge clk);probe=a;mem_valid=1;
        do @(posedge clk);while(!mem_ready);
        if(line_contained!==whole || permit!==split) $fatal(1,"containment at %h",a);
        @(negedge clk);mem_valid=0;
        do @(posedge clk);while(!arvalid);
        if(arlen!==(split ? 8'd15:8'd0) || araddr!==(split ? a&32'hffffff00:a))
            $fatal(1,"unexpected AR at %h",a);
        $display("BOUND base=%h demand=%h original_line=%0d split_line=%0d araddr=%h arlen=%0d",base,a,whole,split,araddr,arlen);
        do @(posedge clk);while(!rsp_valid);
        checks++;
    endtask
    initial begin
        if(!$value$plusargs("base=%h",base)) $fatal(1,"missing base");
        repeat(4) @(negedge clk);resetn=1;begin_valid=1;
        do @(posedge clk);while(!begin_ready);
        @(negedge clk);begin_valid=0;
        do @(posedge clk);while(!retire_ready);
        @(negedge clk);retire_valid=1;@(negedge clk);retire_valid=0;
        do @(posedge clk);while(!result_valid);
        @(negedge clk);token_valid=1;
        do @(posedge clk);while(!token_ready);
        @(negedge clk);token_valid=0;
        do @(posedge clk);while(!(retire_ready && cmd_index==1));
        check(base,base[7:0]==0,base[7:0]==0);
        check(base+256,1,1);
        check(end_prefix-16,1,base[7:0]==0);
        check(end_prefix,1,base[7:0]==0);
        check(end_prefix+256,1,1);
        check(base+32'h16000-16,base[7:0]==0,base[7:0]==0);
        $display("PASS base=%h checked=%0d",base,checks);$finish;
    end
    initial begin #100000;$fatal(1,"deadline");end
endmodule
