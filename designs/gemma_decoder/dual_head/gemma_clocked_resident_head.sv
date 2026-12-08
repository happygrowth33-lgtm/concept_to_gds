module gemma_clocked_resident_head #(parameter integer VOCAB_ROWS=262144, BODY_PORTS=4)(
    input wire clk,resetn,head_clk,head_resetn, output wire head_owner,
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
    // Capture the entire far-side bundle before presenting it to combinational
    // descriptor logic. This makes the physical bundled-data destinations explicit.
    wire s_raw_valid, s_raw_ready, h_raw_valid, h_raw_ready;
    wire [241:0] h_raw_data;
    wire [124:0] s_raw_data;
    wire h_cmd_ready,h_retire_valid,h_retire_ready;
    wire [124:0] h_retire_data;
    (* KEEP="TRUE", DONT_TOUCH="TRUE" *) reg [241:0] h_job;
    (* KEEP="TRUE", DONT_TOUCH="TRUE" *) reg [124:0] s_result;
    reg h_job_valid,s_result_valid,h_inflight,s_outstanding;

    // The bridge acknowledges when its receiving register loads. The system
    // also holds command-ready low until the scheduler accepts that retirement.
    wire bridge_ready;
    assign cmd_ready=bridge_ready && !s_outstanding;
    assign retire_valid=resetn && s_result_valid;
    assign {retire_fault,retire_index,retire_epoch,retire_position,retire_token_id,
            retire_read_bytes,retire_write_bytes}=s_result;
    assign s_raw_ready=!s_result_valid;
    assign h_raw_ready=!h_job_valid;
    assign head_owner=head_resetn && (h_job_valid || h_inflight);
    always @(posedge clk) begin
        if (!resetn) begin s_result_valid<=0;s_outstanding<=0; end
        else begin
            if (cmd_ready && cmd_valid) s_outstanding<=1;
            if (s_raw_valid && s_raw_ready) begin s_result<=s_raw_data;s_result_valid<=1; end
            if (retire_valid && retire_ready) begin s_result_valid<=0;s_outstanding<=0; end
        end
    end
    always @(posedge head_clk) begin
        if (!head_resetn) begin h_job_valid<=0;h_inflight<=0; end
        else begin
            if (h_raw_valid && h_raw_ready) begin h_job<=h_raw_data;h_job_valid<=1; end
            if (h_job_valid && h_cmd_ready) begin h_job_valid<=0;h_inflight<=1; end
            if (h_retire_valid && h_retire_ready) h_inflight<=0;
        end
    end
    (* KEEP_HIERARCHY="yes" *) gemma_head_cdc_bridge bridge(
        .sys_clk(clk),.sys_resetn(resetn),.s_cmd_valid(cmd_valid && !s_outstanding),.s_cmd_ready(bridge_ready),
        .s_cmd_data({cmd_op,cmd_index,cmd_epoch,cmd_position,cmd_width,cmd_rows,cmd_src0,cmd_src1,cmd_src2,cmd_dst}),
        .s_retire_valid(s_raw_valid),.s_retire_ready(s_raw_ready),.s_retire_data(s_raw_data),
        .head_clk(head_clk),.head_resetn(head_resetn),.h_cmd_valid(h_raw_valid),.h_cmd_ready(h_raw_ready),
        .h_cmd_data(h_raw_data),.h_retire_valid(h_retire_valid),.h_retire_ready(h_retire_ready),.h_retire_data(h_retire_data));
    wire [7:0] h_op;
    wire [9:0] h_index;
    wire [15:0] h_epoch,h_position;
    wire [31:0] h_width,h_rows,h_src0,h_src1,h_src2,h_dst;
    assign {h_op,h_index,h_epoch,h_position,h_width,h_rows,h_src0,h_src1,h_src2,h_dst}=h_job;
    gemma_resident_head #(.VOCAB_ROWS(VOCAB_ROWS),.BODY_PORTS(BODY_PORTS)) execution(
        .clk(head_clk),.resetn(head_resetn),.cmd_valid(h_job_valid),.cmd_ready(h_cmd_ready),
        .cmd_op(h_op),.cmd_index(h_index),.cmd_epoch(h_epoch),.cmd_position(h_position),
        .cmd_width(h_width),.cmd_rows(h_rows),.cmd_src0(h_src0),.cmd_src1(h_src1),.cmd_src2(h_src2),.cmd_dst(h_dst),
        .retire_valid(h_retire_valid),.retire_ready(h_retire_ready),.retire_fault(h_retire_data[124]),
        .retire_index(h_retire_data[123:114]),.retire_epoch(h_retire_data[113:98]),
        .retire_position(h_retire_data[97:82]),.retire_token_id(h_retire_data[81:64]),
        .retire_read_bytes(h_retire_data[63:32]),.retire_write_bytes(h_retire_data[31:0]),.*);
endmodule
