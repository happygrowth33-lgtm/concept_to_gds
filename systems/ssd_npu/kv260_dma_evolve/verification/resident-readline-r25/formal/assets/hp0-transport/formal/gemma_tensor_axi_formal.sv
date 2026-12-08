`default_nettype none
// One aligned demand beat per local command. At most one AXI transaction outstanding.
// The AXI fabric uses fixed zero IDs. Reset must include the fabric adapter.
module gemma_tensor_axi #(parameter READ_LINES=0) (
    input wire line_allowed, line_flush,
    input wire clk, reset,
    input wire mem_valid, output wire mem_ready, input wire mem_write,
    input wire [31:0] mem_addr, input wire [127:0] mem_wdata,
    output wire rsp_valid, input wire rsp_ready, output reg rsp_error, output wire [127:0] rsp_data,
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
    reg [127:0] reply_data;
    reg hit_reply, filling, fill_bad, late_last, cancelled;
    reg [3:0] wanted, beat;
    reg victim, fill_slot;
    reg [1:0] valid;
    reg [23:0] tag0, tag1;
    wire same0 = tag0 == mem_addr[31:8];
    wire same1 = tag1 == mem_addr[31:8];
    wire hit0 = valid[0] && same0;
    wire hit1 = valid[1] && same1;
    wire hit = READ_LINES && !line_flush && (hit0 || hit1);
    wire use_line = READ_LINES && line_allowed && !line_flush;
    wire next_slot = !valid[0] ? 1'b0 : !valid[1] ? 1'b1 : victim;
    wire demand_read = mem_ready && mem_valid && !mem_write && mem_addr[3:0]==0;
    wire fill_write = state==R && filling && m_axi_rvalid && !late_last;
    wire good_frame = m_axi_rlast == (beat == 4'd15);
    if (READ_LINES) begin : lines
        // Independent synchronous read/write ports. Only tags reset, never the array.
        (* ram_style="block" *) reg [127:0] data [0:31];
        reg [127:0] from_line;
        always @(posedge clk) begin
            if (fill_write) data[{fill_slot,beat}] <= m_axi_rdata;
            if (demand_read && hit) from_line <= data[{hit1,mem_addr[7:4]}];
        end
        assign rsp_data = hit_reply ? from_line : reply_data;
    end else begin
        assign rsp_data = reply_data;
    end
    assign mem_ready=!reset && state==IDLE;
    assign rsp_valid=!reset && state==REPLY;
    assign m_axi_arvalid=!reset && state==AR;
    assign m_axi_rready=!reset && state==R;
    assign m_axi_awvalid=!reset && state==AW_W && send_aw;
    assign m_axi_wvalid=!reset && state==AW_W && send_w;
    assign m_axi_bready=!reset && state==B;
    assign m_axi_arlen=READ_LINES && filling ? 8'd15 : 8'd0;
    assign m_axi_awlen=0;
    assign m_axi_arsize=4;
    assign m_axi_awsize=4;
    assign m_axi_arburst=1;
    assign m_axi_awburst=1;
    assign m_axi_wstrb=16'hffff;
    assign m_axi_wlast=1;
    always @(posedge clk) begin
        if(reset) begin
            state<=IDLE;
            valid<=0;
            victim<=0;
            filling<=0;
        end else begin
            if (line_flush) begin
                valid<=0;
                cancelled<=1;
            end
            case(state)
            IDLE: if(mem_valid) begin
                rsp_error<=0; reply_data<=0; hit_reply<=0;
                filling<=0;
                if(mem_addr[3:0]!=0) begin rsp_error<=1; state<=REPLY; end
                else if(mem_write) begin
                    if (same0) valid[0]<=0;
                    if (same1) valid[1]<=0;
                    send_aw<=1; send_w<=1; m_axi_awaddr<=mem_addr;
                    m_axi_wdata<=mem_wdata; state<=AW_W;
                end else if (hit) begin
                    hit_reply<=1;
                    state<=REPLY;
                end else begin
                    m_axi_araddr<=use_line ? {mem_addr[31:8],8'd0} : mem_addr;
                    filling<=use_line;
                    if (use_line) begin
                        fill_slot<=next_slot;
                        valid[next_slot]<=0;
                        if (next_slot) tag1<=mem_addr[31:8];
                        else tag0<=mem_addr[31:8];
                        wanted<=mem_addr[7:4];
                        beat<=0;
                        fill_bad<=0;
                        late_last<=0;
                        cancelled<=0;
                    end
                    state<=AR;
                end
            end
            AR: if(m_axi_arready) state<=R;
            R: if(m_axi_rvalid) begin
                if (READ_LINES && filling) begin
                    if (!late_last && beat==wanted) begin
                        reply_data<=m_axi_rdata;
                        if (m_axi_rresp!=0) rsp_error<=1;
                    end
                    if (m_axi_rresp!=0) fill_bad<=1;
                    if (!good_frame || late_last) rsp_error<=1;
                    if (beat!=15) beat<=beat+1'b1;
                    else late_last<=1;
                    if (m_axi_rlast) begin
                        if (good_frame && !late_last && !fill_bad && m_axi_rresp==0 &&
                            !cancelled && !line_flush) begin
                            valid[fill_slot]<=1;
                            victim<=!fill_slot;
                        end
                        state<=REPLY;
                    end
                end else begin
                    reply_data<=m_axi_rdata;
                    rsp_error<=rsp_error || m_axi_rresp!=0 || !m_axi_rlast;
                    if(m_axi_rlast) state<=REPLY;
                end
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
    end
`include "props.vh"
endmodule
`default_nettype wire
