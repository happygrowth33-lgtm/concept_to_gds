module gemma_resident_head_legal2 #(parameter integer VOCAB_ROWS=262144, BODY_PORTS=4)(
    input wire clk,resetn,
    input wire cmd_valid,output wire cmd_ready,input wire [7:0] cmd_op,
    input wire [9:0] cmd_index,input wire [15:0] cmd_epoch,cmd_position,
    input wire [31:0] cmd_width,cmd_rows,cmd_src0,cmd_src1,cmd_src2,cmd_dst,
    output wire retire_valid,input wire retire_ready,output reg retire_fault,
    output reg [9:0] retire_index,output reg [15:0] retire_epoch,retire_position,
    output reg [17:0] retire_token_id,output reg [31:0] retire_read_bytes,retire_write_bytes,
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
    localparam integer ROWS=VOCAB_ROWS/4, SHARD_BYTES=680*ROWS, WEIGHTS=680*VOCAB_ROWS;
    localparam IDLE=0,INIT=1,ACT_START=2,ACT=3,WGT_START=4,WGT=5,SELECT=6,
               WRITE=7,RESPONSE=8,RETIRE=9,BODY_START=10,BODY_WRITE=11,REPHASE=12,GEGLU=13;
    // One FFN matrix is 2048x640 or 640x2048 Q8_0: 1,392,640 bytes, 348,160 per port.
    localparam [31:0] FFN_MATRIX=32'd1392640;
    reg [3:0] state,read_done_mask;
    reg fault;
    reg [31:0] act_base,weights_base,dst;
    reg aw_pending,w_pending;
    reg [17:0] winner;
    reg body,ffn;
    reg [1:0] phase;
    reg [31:0] down_base;
    reg [6:0] blocks;
    reg [7:0] act_beats;
    reg [16:0] shard_rows;
    reg [11:0] body_rows;
    reg [31:0] shard_bytes,total_read;
    localparam CHECK=14,LEGAL=15;
    reg [7:0] c_op; reg [9:0] c_index; reg [15:0] c_epoch,c_position;
    reg [31:0] c_width,c_rows,c_src0,c_src1,c_src2,c_dst;
    reg [32:0] act_end,wgt_end,down_end,dst_end;
    wire is_ffn=c_op==17;
    wire is_body=c_op==16 || is_ffn;
    wire [3:0] active_mask=body && BODY_PORTS==1 ? 4'b0001 : 4'b1111;
    wire body_shape=(c_width==640 && (c_rows==256 || c_rows==1024 || c_rows==2048)) ||
        ((c_width==1024 || c_width==2048) && c_rows==640);
    wire [6:0] blocks_d=c_width==1024 ? 7'd32 : c_width==2048 ? 7'd64 : 7'd20;
    wire [7:0] act_beats_d=c_width==1024 ? 8'd68 : c_width==2048 ? 8'd136 : 8'd43;
    // All legal descriptor products are constants (no variable-size multiplier on the command path).
    wire [31:0] body_weight_bytes=c_width==2048 ? 32'd1392640 : c_width==1024 ? 32'd696320 :
        c_rows==256 ? 32'd174080 : c_rows==1024 ? 32'd696320 : 32'd1392640;
    wire [31:0] weight_bytes_d=is_body ? body_weight_bytes : WEIGHTS;
    // Op17 reads gate then up from src1 (adjacent matrices) and down from src2.
    wire [32:0] act_end_w={1'b0,c_src0}+{act_beats_d,4'b0},
                wgt_end_w={1'b0,c_src1}+(is_ffn ? FFN_MATRIX<<1 : weight_bytes_d);
    wire [32:0] down_end_w={1'b0,c_src2}+FFN_MATRIX;
    wire [32:0] dst_end_w={1'b0,c_dst}+(is_body ? {19'b0,c_rows[11:0],2'b0} : 33'd16);
    wire ffn_legal=BODY_PORTS==4 && c_width==640 && c_rows==640 && c_src2[3:0]==0 &&
        down_end<=33'h080000000 && (act_end<=c_src2 || down_end<=c_src0) &&
        (dst_end<=c_src2 || down_end<=c_dst) && (wgt_end<=c_src2 || down_end<=c_src1);
    wire legal = VOCAB_ROWS>=8 && VOCAB_ROWS<=262144 && VOCAB_ROWS%8==0 &&
        (BODY_PORTS==1 || BODY_PORTS==4) &&
        ((c_op==14 && c_width==640 && c_rows==VOCAB_ROWS) || (c_op==16 && body_shape) ||
         (is_ffn && ffn_legal)) &&
        c_src0[3:0]==0 && c_src1[3:0]==0 && c_dst[3:0]==0 &&
        act_end<=33'h080000000 && wgt_end<=33'h080000000 && dst_end<=33'h080000000 &&
        (act_end<=c_src1 || wgt_end<=c_src0) &&
        (dst_end<=c_src0 || act_end<=c_dst) && (dst_end<=c_src1 || wgt_end<=c_dst);
    assign capability=32'h48455801;
    assign body_capability=32'h42505200 | BODY_PORTS;
    assign cmd_ready=resetn && state==IDLE;
    assign retire_valid=resetn && state==RETIRE;
    wire [31:0] body_awaddr,body_bytes;
    wire [7:0] body_awlen;
    wire body_awvalid,body_wvalid,body_wlast,body_bready,body_done,body_error;
    wire [127:0] body_wdata;
    assign awaddr=body ? body_awaddr : dst; assign awlen=body ? body_awlen : 0;
    assign awsize=4; assign awburst=1;
    assign awvalid=body ? body_awvalid : resetn && state==WRITE && aw_pending;
    assign wvalid=body ? body_wvalid : resetn && state==WRITE && w_pending;
    assign wdata=body ? body_wdata : {110'd0,winner};
    assign wstrb=body ? 16'hffff : 16'h000f; assign wlast=body ? body_wlast : 1'b1;
    assign bready=body ? body_bready : resetn && state==RESPONSE;
    wire [67:0] local_rows;
    gemma_body_writer #(.PORTS(BODY_PORTS)) dense(
        .clk(clk),.resetn(resetn),.capture(body && state==WGT && (!ffn || phase==2)),.start(state==BODY_START),
        .dest(dst),.rows(body_rows),.shard_rows(shard_rows[11:0]),.score_valid(trace_valid),
        .local_row(local_rows),.score_data(trace_score),.done(body_done),.error(body_error),.bytes(body_bytes),
        .awaddr(body_awaddr),.awlen(body_awlen),.awvalid(body_awvalid),.awready(awready),
        .wdata(body_wdata),.wlast(body_wlast),.wvalid(body_wvalid),.wready(wready),
        .bready(body_bready),.bvalid(bvalid),.bresp(bresp));

    wire pairs_done,pairs_fault;
    assign ffn_phase=phase;
    gemma_ffn_pairs pairs(
        .clk(clk),.resetn(resetn),.clear(state==INIT),
        .capture_gate(ffn && state==WGT && phase==0),.capture_up(ffn && state==WGT && phase==1),
        .score_valid(trace_valid),.local_row(local_rows),.score_data(trace_score),
        .run(ffn && phase==1 && (state==WGT || state==GEGLU)),.commit(state==GEGLU),
        .hidden_valid(ffn_hidden_valid),.hidden_index(ffn_hidden_index),
        .hidden_block(ffn_hidden_block),.done(pairs_done),.fault(pairs_fault));

    wire [3:0] reader_done,reader_fault,stream_valid,stream_ready,lane_ready,numeric_fault,rows_complete;
    wire [127:0] stream_data[0:3];
    wire [17:0] best_id[0:3]; wire [31:0] best_key[0:3];
    wire broadcast=state==ACT && stream_valid[0] && (&lane_ready);
    wire [3:0] read_term=reader_done | read_done_mask;
    wire activation_length_ok = retire_read_bytes=={act_beats,4'b0};
    wire full_length_ok = retire_read_bytes==total_read;
    wire error_now=fault || (|(reader_done & reader_fault)) || (|numeric_fault);
    wire [3:0] read_fire=rvalid&rready;
    wire [2:0] accepted_beats={2'd0,read_fire[0]}+read_fire[1]+read_fire[2]+read_fire[3];
    genvar p;
    for(p=0;p<4;p=p+1) begin: port
        wire activation_read = state==ACT_START || state==ACT;
        wire [16:0] rows_seen;
        assign rows_complete[p]=rows_seen==shard_rows;
        assign local_rows[p*17+:17]=rows_seen;
        assign stream_ready[p]=state==ACT ? (p==0 && (&lane_ready)) :
                               state==WGT ? (fault || lane_ready[p]) : 1'b0;
        kv_hp_reader reader(.clk(clk),.resetn(resetn),
            .start((state==WGT_START && active_mask[p]) || (p==0 && state==ACT_START)),
            .base_addr(activation_read ? act_base : weights_base+p*shard_bytes),
            .length_bytes(activation_read ? {20'd0,act_beats,4'b0} : shard_bytes),.busy(),
            .done(reader_done[p]),.fault(reader_fault[p]),
            .stream_valid(stream_valid[p]),.stream_ready(stream_ready[p]),.stream_data(stream_data[p]),
            .m_axi_araddr(araddr[32*p+:32]),.m_axi_arlen(arlen[8*p+:8]),
            .m_axi_arsize(arsize[3*p+:3]),.m_axi_arburst(arburst[2*p+:2]),
            .m_axi_arvalid(arvalid[p]),.m_axi_arready(arready[p]),.m_axi_rdata(rdata[128*p+:128]),
            .m_axi_rresp(rresp[2*p+:2]),.m_axi_rlast(rlast[p]),.m_axi_rvalid(rvalid[p]),.m_axi_rready(rready[p]));
        gemma_head_lane lane(
            .blocks(blocks),.act_beats(act_beats),.rows(shard_rows),.base_id(p*shard_rows),
            .clk(clk),.resetn(resetn && state!=INIT),.start(state==ACT_START),.rephase(state==REPHASE),
            .hidden_valid(ffn_hidden_valid),.hidden_index(ffn_hidden_index),.hidden_block(ffn_hidden_block),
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
            act_base<=0;weights_base<=0;dst<=0;body<=0;ffn<=0;phase<=0;down_base<=0;blocks<=0;act_beats<=0;
            shard_rows<=0;body_rows<=0;shard_bytes<=0;total_read<=0;
        end else begin
            if (state==ACT || state==WGT) begin
                retire_read_bytes<=retire_read_bytes+{25'd0,accepted_beats,4'd0};
                read_done_mask<=read_term;
                if (error_now) fault<=1;
            end
            case(state)
                IDLE: if (cmd_valid) begin
                    c_op<=cmd_op;c_index<=cmd_index;c_epoch<=cmd_epoch;c_position<=cmd_position;
                    c_width<=cmd_width;c_rows<=cmd_rows;c_src0<=cmd_src0;c_src1<=cmd_src1;c_src2<=cmd_src2;c_dst<=cmd_dst;
                    state<=CHECK;
                end
                CHECK: begin
                    act_end<=act_end_w;wgt_end<=wgt_end_w;down_end<=down_end_w;dst_end<=dst_end_w;
                    state<=LEGAL;
                end
                LEGAL: begin
                    retire_index<=c_index;retire_epoch<=c_epoch;retire_position<=c_position;
                    retire_token_id<=0;retire_read_bytes<=0;retire_write_bytes<=0;
                    act_base<=c_src0;weights_base<=c_src1;dst<=c_dst;
                    body<=is_body;ffn<=is_ffn;phase<=0;down_base<=c_src2;
                    blocks<=blocks_d;act_beats<=act_beats_d;
                    body_rows<=c_rows[11:0];
                    shard_rows<=is_ffn ? 17'd512 : is_body ? (BODY_PORTS==1 ? c_rows[16:0] : c_rows[18:2]) : ROWS;
                    shard_bytes<=is_body ? (BODY_PORTS==1 ? body_weight_bytes : body_weight_bytes>>2) : SHARD_BYTES;
                    total_read<=weight_bytes_d+{act_beats_d,4'b0};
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
                WGT: if ((read_term & active_mask)==active_mask) begin
                    if (error_now || !full_length_ok) begin retire_fault<=1;state<=RETIRE;end
                    else if ((rows_complete & active_mask)==active_mask) begin
                        if (!body) state<=SELECT;
                        else if (!ffn || phase==2) state<=BODY_START;
                        else if (phase==0) begin
                            weights_base<=weights_base+FFN_MATRIX;state<=REPHASE;
                        end else state<=GEGLU;
                    end
                end
                // GEGLU overlaps the up stream; the lanes take the hidden activation only once idle.
                GEGLU: if (pairs_done) begin
                    if (pairs_fault) begin retire_fault<=1;state<=RETIRE;end
                    else begin
                        weights_base<=down_base;blocks<=64;shard_rows<=17'd160;state<=REPHASE;
                    end
                end
                REPHASE: begin
                    phase<=phase+1'b1;total_read<=total_read+FFN_MATRIX;read_done_mask<=0;state<=WGT_START;
                end
                BODY_START:state<=BODY_WRITE;
                BODY_WRITE: if(body_done) begin
                    retire_fault<=body_error || body_bytes!={18'd0,body_rows,2'b0};
                    retire_write_bytes<=body_bytes;state<=RETIRE;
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
