module gemma_resident_head #(parameter integer VOCAB_ROWS=262144)(
    input wire clk,resetn,
    input wire cmd_valid,output wire cmd_ready,input wire [7:0] cmd_op,
    input wire [9:0] cmd_index,input wire [15:0] cmd_epoch,cmd_position,
    input wire [31:0] cmd_width,cmd_rows,cmd_src0,cmd_src1,cmd_dst,
    output wire retire_valid,input wire retire_ready,output reg retire_fault,
    output reg [9:0] retire_index,output reg [15:0] retire_epoch,retire_position,
    output reg [17:0] retire_token_id,output reg [31:0] retire_read_bytes,retire_write_bytes,
    output wire [31:0] capability,
    // Port p occupies slice [p*WIDTH +: WIDTH]. Common clock and in-order RID=0.
    output wire [127:0] araddr,output wire [31:0] arlen,output wire [11:0] arsize,
    output wire [7:0] arburst,output wire [3:0] arvalid,input wire [3:0] arready,
    input wire [511:0] rdata,input wire [7:0] rresp,input wire [3:0] rlast,rvalid,
    output wire [3:0] rready,
    // One 128-bit AXI writer, aligned address and low four byte enables.
    output wire [31:0] awaddr,output wire [7:0] awlen,output wire [2:0] awsize,
    output wire [1:0] awburst,output wire awvalid,input wire awready,
    output wire [127:0] wdata,output wire [15:0] wstrb,output wire wlast,
    output wire wvalid,input wire wready,input wire bvalid,output wire bready,input wire [1:0] bresp,
    output wire [3:0] trace_valid,output wire [71:0] trace_id,output wire [127:0] trace_score
);
    localparam integer ROWS=VOCAB_ROWS/4, SHARD_BYTES=680*ROWS, WEIGHTS=680*VOCAB_ROWS;
    localparam IDLE=0,INIT=1,ACT_START=2,ACT=3,WGT_START=4,WGT=5,SELECT=6,
               WRITE=7,RESPONSE=8,RETIRE=9;
    reg [3:0] state,read_done_mask;
    reg fault;
    reg [31:0] act_base,weights_base,dst;
    reg aw_pending,w_pending;
    reg [17:0] winner;
    wire [32:0] act_end={1'b0,cmd_src0}+33'd688, wgt_end={1'b0,cmd_src1}+WEIGHTS;
    wire [32:0] dst_end={1'b0,cmd_dst}+33'd16;
    wire legal = VOCAB_ROWS >= 8 && VOCAB_ROWS <= 262144 && VOCAB_ROWS%8==0 &&
        cmd_op==14 && cmd_width==640 && cmd_rows==VOCAB_ROWS &&
        cmd_src0[3:0]==0 && cmd_src1[3:0]==0 && cmd_dst[3:0]==0 &&
        act_end<=33'h080000000 && wgt_end<=33'h080000000 && dst_end<=33'h080000000 &&
        (act_end<=cmd_src1 || wgt_end<=cmd_src0) &&
        (dst_end<=cmd_src0 || act_end<=cmd_dst) && (dst_end<=cmd_src1 || wgt_end<=cmd_dst);
    assign capability=32'h48455801;
    assign cmd_ready=resetn && state==IDLE;
    assign retire_valid=resetn && state==RETIRE;
    assign awaddr=dst; assign awlen=0; assign awsize=4; assign awburst=1;
    assign awvalid=resetn && state==WRITE && aw_pending;
    assign wvalid=resetn && state==WRITE && w_pending;
    assign wdata={110'd0,winner}; assign wstrb=16'h000f; assign wlast=1;
    assign bready=resetn && state==RESPONSE;

    wire [3:0] reader_done,reader_fault,stream_valid,stream_ready,lane_ready,numeric_fault,rows_complete;
    wire [127:0] stream_data[0:3];
    wire [17:0] best_id[0:3]; wire [31:0] best_key[0:3];
    wire broadcast=state==ACT && stream_valid[0] && (&lane_ready);
    wire [3:0] read_term=reader_done | read_done_mask;
    wire activation_length_ok = retire_read_bytes==32'd688;
    wire full_length_ok = retire_read_bytes==688+WEIGHTS;
    wire error_now=fault || (|(reader_done & reader_fault)) || (|numeric_fault);
    wire [3:0] read_fire=rvalid&rready;
    wire [2:0] accepted_beats={2'd0,read_fire[0]}+read_fire[1]+read_fire[2]+read_fire[3];
    genvar p;
    for(p=0;p<4;p=p+1) begin: port
        wire activation_read = state==ACT_START || state==ACT;
        wire [16:0] rows_seen;
        assign rows_complete[p]=rows_seen==ROWS;
        assign stream_ready[p]=state==ACT ? (p==0 && (&lane_ready)) :
                               state==WGT ? (fault || lane_ready[p]) : 1'b0;
        kv_hp_reader reader(.clk(clk),.resetn(resetn),
            .start(state==WGT_START || (p==0 && state==ACT_START)),
            .base_addr(activation_read ? act_base : weights_base+p*SHARD_BYTES),
            .length_bytes(activation_read ? 32'd688 : SHARD_BYTES),.busy(),
            .done(reader_done[p]),.fault(reader_fault[p]),
            .stream_valid(stream_valid[p]),.stream_ready(stream_ready[p]),.stream_data(stream_data[p]),
            .m_axi_araddr(araddr[32*p+:32]),.m_axi_arlen(arlen[8*p+:8]),
            .m_axi_arsize(arsize[3*p+:3]),.m_axi_arburst(arburst[2*p+:2]),
            .m_axi_arvalid(arvalid[p]),.m_axi_arready(arready[p]),.m_axi_rdata(rdata[128*p+:128]),
            .m_axi_rresp(rresp[2*p+:2]),.m_axi_rlast(rlast[p]),.m_axi_rvalid(rvalid[p]),.m_axi_rready(rready[p]));
        gemma_head_lane #(.ROWS(ROWS),.BASE_ID(p*ROWS)) lane(
            .clk(clk),.resetn(resetn && state!=INIT),.start(state==ACT_START),
            .beat_valid(broadcast || (state==WGT && !fault && stream_valid[p])),
            .beat_ready(lane_ready[p]),.beat_data(state==ACT ? stream_data[0] : stream_data[p]),
            .score_valid(trace_valid[p]),.score_id(trace_id[18*p+:18]),.score_bits(trace_score[32*p+:32]),
            .rows_seen(rows_seen),.numeric_fault(numeric_fault[p]),.best_key(best_key[p]),.best_id(best_id[p]),.best_bits());
    end
    wire left=best_key[1]>best_key[0],right=best_key[3]>best_key[2];
    wire [1:0] left_port={1'b0,left},right_port={1'b1,right};
    wire [1:0] winning_port=best_key[right_port]>best_key[left_port] ? right_port : left_port;
    always @(posedge clk) begin
        if (!resetn) begin
            state<=IDLE;retire_fault<=0;retire_token_id<=0;retire_epoch<=0;
            retire_position<=0;retire_index<=0;retire_read_bytes<=0;retire_write_bytes<=0;
            fault<=0;read_done_mask<=0;aw_pending<=0;w_pending<=0;winner<=0;
            act_base<=0;weights_base<=0;dst<=0;
        end else begin
            if (state==ACT || state==WGT) begin
                retire_read_bytes<=retire_read_bytes+{25'd0,accepted_beats,4'd0};
                read_done_mask<=read_term;
                if (error_now) fault<=1;
            end
            case(state)
                IDLE: if (cmd_valid) begin
                    retire_index<=cmd_index;retire_epoch<=cmd_epoch;retire_position<=cmd_position;
                    retire_token_id<=0;retire_read_bytes<=0;retire_write_bytes<=0;
                    act_base<=cmd_src0;weights_base<=cmd_src1;dst<=cmd_dst;
                    fault<=0;read_done_mask<=0;retire_fault<=!legal;
                    state<=legal ? INIT : RETIRE;
                end
                INIT: state<=ACT_START;
                ACT_START: state<=ACT;
                ACT: if (read_term[0]) begin
                    if(error_now || !activation_length_ok) begin retire_fault<=1;state<=RETIRE;end
                    else begin read_done_mask<=0;state<=WGT_START;end
                end
                WGT_START: state<=WGT;
                WGT: if (&read_term) begin
                    if (error_now || !full_length_ok) begin retire_fault<=1;state<=RETIRE;end
                    else if (&rows_complete) state<=SELECT;
                end
                SELECT: begin winner<=best_id[winning_port];aw_pending<=1;w_pending<=1;state<=WRITE;end
                WRITE: begin
                    if(awready) aw_pending<=0;
                    if(wready && w_pending) begin w_pending<=0;retire_write_bytes<=4;end
                    if((!aw_pending || awready) && (!w_pending || wready)) state<=RESPONSE;
                end
                RESPONSE: if(bvalid) begin
                    retire_fault<=bresp!=0;
                    if(bresp==0) retire_token_id<=winner;
                    state<=RETIRE;
                end
                RETIRE: if(retire_ready) state<=IDLE;
                default: state<=IDLE;
            endcase
        end
    end
endmodule
