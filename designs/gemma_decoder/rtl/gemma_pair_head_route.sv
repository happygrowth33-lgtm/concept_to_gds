module gemma_pair_head_route #(parameter integer VOCAB_ROWS=262144, BODY_PORTS=4)(
    input wire clk,resetn,cmd_shared,input wire [31:0] cmd_second_src0,cmd_second_dst,cmd_read_bytes,cmd_write_bytes,
    output wire second_retire_ok,second_only_failed,
    input wire cmd_valid,output wire cmd_ready,input wire [7:0] cmd_op,
    input wire [9:0] cmd_index,input wire [15:0] cmd_epoch,cmd_position,
    input wire [31:0] cmd_width,cmd_rows,cmd_src0,cmd_src1,cmd_src2,cmd_dst,
    output wire retire_valid,input wire retire_ready,output wire retire_fault,
    output wire [9:0] retire_index,output wire [15:0] retire_epoch,retire_position,
    output wire [17:0] retire_token_id,output wire [31:0] retire_read_bytes,retire_write_bytes,
    output wire [31:0] capability,
    // Port p occupies slice [p*WIDTH +: WIDTH]. Common clock and in-order RID=0.
    output wire [127:0] araddr,output wire [31:0] arlen,output wire [11:0] arsize,
    output wire [7:0] arburst,output wire [3:0] arvalid,input wire [3:0] arready,
    input wire [511:0] rdata,input wire [7:0] rresp,input wire [3:0] rlast,rvalid,
    output wire [3:0] rready,
    // Head writes one token with four byte enables. Body writes dense full beats.
    output wire [31:0] awaddr,output wire [7:0] awlen,output wire [2:0] awsize,
    output wire [1:0] awburst,output wire awvalid,input wire awready,
    output wire [127:0] wdata,output wire [15:0] wstrb,output wire wlast,
    output wire wvalid,input wire wready,input wire bvalid,output wire bready,input wire [1:0] bresp,
    output wire [3:0] trace_valid,output wire [71:0] trace_id,output wire [127:0] trace_score,
    output wire [31:0] body_capability,
    // Op17 trace: phase 0 gate, 1 up, 2 down on trace_valid, then the 64 Q8 hidden blocks.
    output wire [1:0] ffn_phase,output wire ffn_hidden_valid,
    output wire [5:0] ffn_hidden_index,output wire [271:0] ffn_hidden_block
);
    wire [0:0] scalar_cmd_ready, paired_cmd_ready;
    assign cmd_ready=cmd_shared ? paired_cmd_ready : scalar_cmd_ready;
    wire [0:0] scalar_retire_valid, paired_retire_valid;
    assign retire_valid=cmd_shared ? paired_retire_valid : scalar_retire_valid;
    wire [0:0] scalar_retire_fault, paired_retire_fault;
    assign retire_fault=cmd_shared ? paired_retire_fault : scalar_retire_fault;
    wire [9:0] scalar_retire_index, paired_retire_index;
    assign retire_index=cmd_shared ? paired_retire_index : scalar_retire_index;
    wire [15:0] scalar_retire_epoch, paired_retire_epoch;
    assign retire_epoch=cmd_shared ? paired_retire_epoch : scalar_retire_epoch;
    wire [15:0] scalar_retire_position, paired_retire_position;
    assign retire_position=cmd_shared ? paired_retire_position : scalar_retire_position;
    wire [17:0] scalar_retire_token_id, paired_retire_token_id;
    assign retire_token_id=cmd_shared ? paired_retire_token_id : scalar_retire_token_id;
    wire [31:0] scalar_retire_read_bytes, paired_retire_read_bytes;
    assign retire_read_bytes=cmd_shared ? paired_retire_read_bytes : scalar_retire_read_bytes;
    wire [31:0] scalar_retire_write_bytes, paired_retire_write_bytes;
    assign retire_write_bytes=cmd_shared ? paired_retire_write_bytes : scalar_retire_write_bytes;
    wire [127:0] scalar_araddr, paired_araddr;
    assign araddr=cmd_shared ? paired_araddr : scalar_araddr;
    wire [31:0] scalar_arlen, paired_arlen;
    assign arlen=cmd_shared ? paired_arlen : scalar_arlen;
    wire [3:0] scalar_arvalid, paired_arvalid;
    assign arvalid=cmd_shared ? paired_arvalid : scalar_arvalid;
    wire [3:0] scalar_rready, paired_rready;
    assign rready=cmd_shared ? paired_rready : scalar_rready;
    wire [31:0] scalar_awaddr, paired_awaddr;
    assign awaddr=cmd_shared ? paired_awaddr : scalar_awaddr;
    wire [7:0] scalar_awlen, paired_awlen;
    assign awlen=cmd_shared ? paired_awlen : scalar_awlen;
    wire [0:0] scalar_awvalid, paired_awvalid;
    assign awvalid=cmd_shared ? paired_awvalid : scalar_awvalid;
    wire [127:0] scalar_wdata, paired_wdata;
    assign wdata=cmd_shared ? paired_wdata : scalar_wdata;
    wire [15:0] scalar_wstrb, paired_wstrb;
    assign wstrb=cmd_shared ? paired_wstrb : scalar_wstrb;
    wire [0:0] scalar_wlast, paired_wlast;
    assign wlast=cmd_shared ? paired_wlast : scalar_wlast;
    wire [0:0] scalar_wvalid, paired_wvalid;
    assign wvalid=cmd_shared ? paired_wvalid : scalar_wvalid;
    wire [0:0] scalar_bready, paired_bready;
    assign bready=cmd_shared ? paired_bready : scalar_bready;
    gemma_resident_head #(.VOCAB_ROWS(VOCAB_ROWS),.BODY_PORTS(BODY_PORTS)) scalar(
        .cmd_valid(cmd_valid && !cmd_shared),.retire_ready(retire_ready && !cmd_shared),
        .cmd_ready(scalar_cmd_ready),
        .retire_valid(scalar_retire_valid),
        .retire_fault(scalar_retire_fault),
        .retire_index(scalar_retire_index),
        .retire_epoch(scalar_retire_epoch),
        .retire_position(scalar_retire_position),
        .retire_token_id(scalar_retire_token_id),
        .retire_read_bytes(scalar_retire_read_bytes),
        .retire_write_bytes(scalar_retire_write_bytes),
        .araddr(scalar_araddr),
        .arlen(scalar_arlen),
        .arvalid(scalar_arvalid),
        .rready(scalar_rready),
        .awaddr(scalar_awaddr),
        .awlen(scalar_awlen),
        .awvalid(scalar_awvalid),
        .wdata(scalar_wdata),
        .wstrb(scalar_wstrb),
        .wlast(scalar_wlast),
        .wvalid(scalar_wvalid),
        .bready(scalar_bready),.*);
    wire [1:0] faults;
    wire [15:0] epochs[2],positions[2];wire [9:0] indices[2];
    wire [63:0] reads,writes;
    wire [1:0] complete;
    assign second_only_failed=cmd_shared && complete[0] && faults==2'b10;
    assign paired_retire_fault=|faults;
    assign paired_retire_token_id=0;
    assign paired_retire_index=indices[0];assign paired_retire_epoch=epochs[0];assign paired_retire_position=positions[0];
    assign paired_retire_read_bytes=reads[31:0];assign paired_retire_write_bytes=writes[31:0];
    assign second_retire_ok=(&complete) && !faults[1] && epochs[1]==cmd_epoch && positions[1]==cmd_position+16'd1 &&
        indices[1]==cmd_index && reads[63:32]==cmd_read_bytes && writes[63:32]==cmd_write_bytes;
    gemma_paired_head paired(.clk,.resetn,.cmd_valid(cmd_valid && cmd_shared),.pair_mode(1'b1),
        .epoch(cmd_epoch),.position(cmd_position),.index(cmd_index),.opcode(cmd_op),.width(cmd_width),.rows(cmd_rows),
        .act0(cmd_src0),.act1(cmd_second_src0),.weight(cmd_src1),.down_weight(cmd_src2),.dst0(cmd_dst),.dst1(cmd_second_dst),
        .cmd_ready(paired_cmd_ready),.retire_valid(paired_retire_valid),.retire_ready(retire_ready && cmd_shared),
        .fault(faults),.logical_read(reads),.logical_write(writes),.individual_retire(complete),
        .retired_position(positions),.retired_epoch(epochs),.retired_index(indices),
        .read_phase(),.agreement_error(),.score_valid(),.phase_out(),.row_id(),.row_value(),.hidden_valid(),.hidden_index(),
        .hidden(),.product_valid(),.product(),.rresp,.bresp,.arready,.rvalid,.rlast,.rdata,.awready,.wready,.bvalid,
        .araddr(paired_araddr),
        .arlen(paired_arlen),
        .arvalid(paired_arvalid),
        .rready(paired_rready),
        .awaddr(paired_awaddr),
        .awlen(paired_awlen),
        .awvalid(paired_awvalid),
        .wdata(paired_wdata),
        .wstrb(paired_wstrb),
        .wlast(paired_wlast),
        .wvalid(paired_wvalid),
        .bready(paired_bready));
endmodule
