`timescale 1ns/1ps
/* Discovery-only AXI-Lite fixture for the separate owner's actual CSR source.
 * No data engines or model inference are present. */
module discovery_tb #(parameter integer MASK = 0, PROFILE = 0, WARM = 0, GATHERED = 0);
    reg clk=0, resetn=0, arvalid=0;
    reg [15:0] addr=0;
    wire arready,rvalid,begin_valid,token_valid;
    wire [1:0] rresp;
    wire [31:0] data;
    always #5 clk=~clk;
    gemma_decoder_control #(.OP_MASK(MASK)) ctrl(
        .clk(clk),.resetn(resetn),.s_axi_awaddr(16'd0),.s_axi_awvalid(1'b0),
        .s_axi_wdata(32'd0),.s_axi_wstrb(4'd0),.s_axi_wvalid(1'b0),.s_axi_bready(1'b1),
        .s_axi_araddr(addr),.s_axi_arvalid(arvalid),.s_axi_arready(arready),
        .s_axi_rdata(data),.s_axi_rresp(rresp),.s_axi_rvalid(rvalid),.s_axi_rready(1'b1),
        .begin_valid(begin_valid),.begin_ready(1'b1),.token_valid(token_valid),.token_ready(1'b1),
        .result_valid(1'b0),.result_is_begin(1'b0),.result_has_token(1'b0),
        .result_status(2'd0),.result_token_id(32'd0),.issued_commands(32'd0),
        .retired_commands(32'd0),.stale_completions(32'd0),
        .cmd_index(10'd0),.all_endpoints_idle(1'b1));
    task check(input [15:0] offset,input [31:0] want);
        begin
            @(negedge clk);addr=offset;arvalid=1;
            @(posedge clk);if(!arready)$fatal(1,"address not accepted");
            @(negedge clk);arvalid=0;
            if (!rvalid || rresp || data!==want || begin_valid || token_valid)
                $fatal(1,"offset=%h data=%h expected=%h",offset,data,want);
        end
    endtask
    initial begin
        repeat(3) @(negedge clk);resetn=1;
        check(0,32'h47444501);check(8,0);check('h58,2048);check('h5c,90112);
        check('h60,108527616);check('h64,4194304);check('h68,PROFILE);
        check('h6c,WARM);check('h70,GATHERED);check('h74,MASK);check('h78,0);
        check('h7c,1);check('h44,0);check('h48,0);
        $display("PASS GDE1 CSR RTL AXI-Lite discovery: profile %08x, mask %08x, warm=%0d, gather=%0d, idle=1, published=0, counters=0, doorbells=0",PROFILE,MASK,WARM,GATHERED);
        $finish;
    end
endmodule
