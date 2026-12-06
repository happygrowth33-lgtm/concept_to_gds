module head_control_proof(input clk, resetn, input busy, done, fault,
    input [11:0] s_axi_awaddr, s_axi_araddr, input [31:0] s_axi_wdata,
    input [3:0] s_axi_wstrb, input s_axi_awvalid, s_axi_wvalid, s_axi_arvalid, s_axi_bready, s_axi_rready);
    wire [31:0] base0,len0,base1,len1,base2,len2,base3,len3,rows, s_axi_rdata;
    wire [1:0] s_axi_bresp,s_axi_rresp;
    wire s_axi_awready,s_axi_wready,s_axi_arready,s_axi_bvalid,s_axi_rvalid,start,mode_dual,head_mode;
    wire [6:0] result_word;
    kv_head_control dut(.s_axi_awprot(3'b0),.s_axi_arprot(3'b0),.cycles(32'b0),.bytes0(32'b0),.bytes1(32'b0),.bytes2(32'b0),.bytes3(32'b0),.check2(32'b0),.check3(32'b0),.check0(32'b0),.check1(32'b0),.result_data(32'b0),.*);
    reg past_valid=0;
    always @(posedge clk) begin
        past_valid<=1;
        if (!past_valid) assume(!resetn);
        if (past_valid && resetn && $past(resetn)) begin
            if ($past(s_axi_rvalid && !s_axi_rready))
                assert(s_axi_rvalid && {s_axi_rdata,s_axi_rresp}==$past({s_axi_rdata,s_axi_rresp}));
            if ($past(s_axi_bvalid && !s_axi_bready)) assert(s_axi_bvalid && s_axi_bresp==$past(s_axi_bresp));
            if ($past(busy || start)) assert({len0,base0,len1,base1,len2,base2,len3,base3,rows,mode_dual,head_mode} ==
                                         $past({len0,base0,len1,base1,len2,base2,len3,base3,rows,mode_dual,head_mode}));
            if (start && head_mode) begin
                assert(mode_dual && rows>=2 && rows<=65536 && !rows[0]);
                assert(len0==len1 && len0==len2 && len0==len3 && len0==688+rows*680);
            end
        end
    end
endmodule
