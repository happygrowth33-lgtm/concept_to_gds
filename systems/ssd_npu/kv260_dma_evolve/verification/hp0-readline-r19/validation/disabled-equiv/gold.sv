`default_nettype none
// One aligned AXI4 beat per memory command. One transaction outstanding.
// The AXI fabric uses fixed zero IDs. Reset must include the fabric adapter.
module gold(input wire line_allowed, line_flush,
    input wire clk, reset,
    input wire mem_valid, output wire mem_ready, input wire mem_write,
    input wire [31:0] mem_addr, input wire [127:0] mem_wdata,
    output wire rsp_valid, input wire rsp_ready, output reg rsp_error, output reg [127:0] rsp_data,
    output wire m_axi_arvalid, input wire m_axi_arready, output reg [31:0] m_axi_araddr,
    output wire [7:0] m_axi_arlen, output wire [2:0] m_axi_arsize, output wire [1:0] m_axi_arburst,
    input wire m_axi_rvalid, output wire m_axi_rready, input wire [127:0] m_axi_rdata,
    input wire [1:0] m_axi_rresp, input wire m_axi_rlast,
    output wire m_axi_awvalid, input wire m_axi_awready, output reg [31:0] m_axi_awaddr,
    output wire [7:0] m_axi_awlen, output wire [2:0] m_axi_awsize, output wire [1:0] m_axi_awburst,
    output wire m_axi_wvalid, input wire m_axi_wready, output reg [127:0] m_axi_wdata,
    output wire [15:0] m_axi_wstrb, output wire m_axi_wlast,
    input wire m_axi_bvalid, output wire m_axi_bready, input wire [1:0] m_axi_bresp
);
    localparam IDLE=0, AR=1, R=2, AW_W=3, B=4, REPLY=5;
    reg [2:0] state;
    reg send_aw,send_w;
    assign mem_ready=!reset && state==IDLE;
    assign rsp_valid=!reset && state==REPLY;
    assign m_axi_arvalid=!reset && state==AR;
    assign m_axi_rready=!reset && state==R;
    assign m_axi_awvalid=!reset && state==AW_W && send_aw;
    assign m_axi_wvalid=!reset && state==AW_W && send_w;
    assign m_axi_bready=!reset && state==B;
    assign m_axi_arlen=0;
    assign m_axi_awlen=0;
    assign m_axi_arsize=4;
    assign m_axi_awsize=4;
    assign m_axi_arburst=1;
    assign m_axi_awburst=1;
    assign m_axi_wstrb=16'hffff;
    assign m_axi_wlast=1;
    always @(posedge clk) begin
        if(reset) state<=IDLE;
        else case(state)
            IDLE: if(mem_valid) begin
                rsp_error<=0; rsp_data<=0;
                if(mem_addr[3:0]!=0) begin rsp_error<=1; state<=REPLY; end
                else if(mem_write) begin
                    send_aw<=1; send_w<=1; m_axi_awaddr<=mem_addr;
                    m_axi_wdata<=mem_wdata; state<=AW_W;
                end else begin m_axi_araddr<=mem_addr; state<=AR; end
            end
            AR: if(m_axi_arready) state<=R;
            R: if(m_axi_rvalid) begin
                rsp_data<=m_axi_rdata;
                rsp_error<=rsp_error || m_axi_rresp!=0 || !m_axi_rlast;
                if(m_axi_rlast) state<=REPLY;
            end
            AW_W: begin
                if(m_axi_awready) send_aw<=0;
                if(m_axi_wready) send_w<=0;
                if((!send_aw || m_axi_awready) && (!send_w || m_axi_wready)) state<=B;
            end
            B: if(m_axi_bvalid) begin rsp_error<=m_axi_bresp!=0; state<=REPLY; end
            REPLY: if(rsp_ready) state<=IDLE;
            default: state<=IDLE;
        endcase
    end
endmodule
`default_nettype wire
