// The clamp is used only by the named white-box drain case. All AXI traffic remains real.
module probe (
    input wire clk, resetn, cmd_valid, clamp, retire_ready,
    input wire [7:0] opcode, input wire [31:0] width, rows, act0, act1, weight, down_weight, dst0, dst1,
    output wire cmd_ready, retire_valid, output wire [1:0] fault, individual_retire, read_phase,
    output wire [63:0] logical_read, logical_write, output wire [15:0] retired_position[2], retired_epoch[2],
    output wire [9:0] retired_index[2],
    output wire [127:0] araddr, output wire [31:0] arlen, output wire [3:0] arvalid,
    input wire [3:0] arready, input wire [511:0] rdata,input wire [3:0] rlast,rvalid,output wire [3:0] rready,
    output wire [31:0] awaddr,output wire [7:0] awlen,output wire awvalid,input wire awready,
    output wire [127:0] wdata,output wire [15:0] wstrb,output wire wvalid,wlast,input wire wready,
    input wire [7:0] rresp,input wire [1:0] bresp,input wire bvalid,output wire bready,
    output wire [3:0] effective_lane_ready, compute_offer, lane_backpressure, output wire [3:0] lane_valid, output wire sticky
);
    gemma_paired_head head(.position(16'd510),.epoch(16'd9),.index(opcode==17 ? 10'd30 : 10'd6),
        .pair_mode(1'b1),.agreement_error(),.score_valid(),.phase_out(),.row_id(),.row_value(),
        .hidden_valid(),.hidden_index(),.hidden(),.product_valid(),.product(),.*);
    assign effective_lane_ready=head.lane_ready;
    for(genvar p=0;p<4;p++) assign compute_offer[p]=head.ports[p].lane.beat_valid;
    assign lane_backpressure=head.stream_valid & ~head.lane_ready;
    assign lane_valid=head.stream_valid;
    assign sticky=head.sticky_fault;
    always @(posedge clk) begin
        if(clamp) force head.lane_ready=4'b0;
        else release head.lane_ready;
    end
endmodule
