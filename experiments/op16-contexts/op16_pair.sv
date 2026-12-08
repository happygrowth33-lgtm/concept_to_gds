module op16_pair (
    input wire clk,resetn,cmd_valid,pair_mode,input wire [15:0] position,
    input wire [31:0] act0,act1,weight,dst0,dst1,
    output wire cmd_ready,retire_valid,input wire retire_ready,output wire [1:0] fault,
    output wire [63:0] logical_read,logical_write,
    output wire [127:0] araddr, output wire [31:0] arlen, output wire [3:0] arvalid,
    input wire [3:0] arready, input wire [511:0] rdata,input wire [3:0] rlast,rvalid,output wire [3:0] rready,
    output wire [31:0] awaddr,output wire [7:0] awlen,output wire awvalid,input wire awready,
    output wire [127:0] wdata, output wire [15:0] wstrb, output wire wvalid,wlast, input wire wready,
    input wire bvalid,output wire bready,output wire [1:0] read_phase,output wire agreement_error,output wire [3:0] slot_taken,score_valid,score_position,waiting_input
);
    localparam IDLE=0, ACT_START=1, ACT=2, WGT_START=3, WGT=4,
               WRITE_START=5, WRITE=6, RETIRE=7;
    reg [2:0] state;
    reg act_position,write_position;
    reg [31:0] matrix_base,activation_base[0:1],result_base[0:1];
    wire act_phase=state==ACT || state==ACT_START;
    assign cmd_ready=state==IDLE && pair_mode;
    assign retire_valid=state==RETIRE;
    assign read_phase=act_phase ? {1'b0,act_position} : 2'd2;
    assign agreement_error=0;
    wire [3:0] lane_ready,act_done,stream_valid,reader_done,reader_fault,lane_fault,rows_complete;
    reg [3:0] read_finished;
    reg sticky_fault;
    wire broadcast=state==ACT && stream_valid[0] && (&lane_ready);
    wire [127:0] stream[0:3];
    wire [67:0] local_row;
    wire [127:0] scores;
    reg [31:0] weight_bytes[0:3],act_bytes[0:1];
    for(genvar p=0;p<4;p=p+1) begin: ports
        wire consume=state==ACT ? (p==0 && (&lane_ready)) : state==WGT && lane_ready[p];
        kv_hp_reader reader(.clk,.resetn,
            .start(state==WGT_START || (p==0 && state==ACT_START)),
            .base_addr(act_phase ? activation_base[act_position] : matrix_base+p*32'd348160),
            .length_bytes(act_phase ? 32'd688 : 32'd348160),.busy(),.done(reader_done[p]),.fault(reader_fault[p]),
            .stream_valid(stream_valid[p]),.stream_ready(consume),.stream_data(stream[p]),
            .m_axi_araddr(araddr[32*p+:32]),.m_axi_arlen(arlen[8*p+:8]),.m_axi_arsize(),.m_axi_arburst(),
            .m_axi_arvalid(arvalid[p]),.m_axi_arready(arready[p]),.m_axi_rdata(rdata[128*p+:128]),
            .m_axi_rresp(2'b00),.m_axi_rlast(rlast[p]),.m_axi_rvalid(rvalid[p]),.m_axi_rready(rready[p]));
        wire dot_ready;
        assign waiting_input[p]=state==WGT && dot_ready && !slot_taken[p];
        op16_context_lane lane(.clk,.resetn,.act_start(state==ACT_START),.act_phase,.act_position,
            .beat_valid(broadcast || (state==WGT && stream_valid[p])),.beat_data(state==ACT ? stream[0] : stream[p]),
            .beat_ready(lane_ready[p]),.activation_done(act_done[p]),.score_valid(score_valid[p]),
            .score_position(score_position[p]),.score_data(scores[32*p+:32]),.row(local_row[17*p+:17]),
            .fault(lane_fault[p]),.dot_ready_for_input(dot_ready),.slot_taken(slot_taken[p]));
        assign rows_complete[p]=local_row[17*p+:17]==512;
        always @(posedge clk)
            if(!resetn || (cmd_valid && cmd_ready)) weight_bytes[p]<=0;
            else if(state==WGT && stream_valid[p] && consume) weight_bytes[p]<=weight_bytes[p]+16;
    end
    wire [31:0] shared_bytes=weight_bytes[0]+weight_bytes[1]+weight_bytes[2]+weight_bytes[3];
    wire [1:0] writer_done,writer_fault,av,wv,wl,br;
    wire [31:0] wa[0:1];wire [7:0] len[0:1];wire [127:0] wd[0:1];
    for(genvar h=0;h<2;h=h+1) begin: destinations
        assign logical_read[32*h+:32]=act_bytes[h]+shared_bytes;
        gemma_body_writer writer(.clk,.resetn,.capture(state==WGT),.start(state==WRITE_START && write_position==h),
            .dest(result_base[h]),.rows(12'd2048),.shard_rows(12'd512),
            .score_valid(score_valid & (h==0 ? ~score_position : score_position)),.local_row,
            .score_data(scores),.done(writer_done[h]),.error(writer_fault[h]),.bytes(logical_write[32*h+:32]),
            .awaddr(wa[h]),.awlen(len[h]),.awvalid(av[h]),.awready(awready && write_position==h),
            .wdata(wd[h]),.wlast(wl[h]),.wvalid(wv[h]),.wready(wready && write_position==h),
            .bready(br[h]),.bvalid(bvalid && write_position==h),.bresp(2'b00));
    end
    assign awaddr=wa[write_position];assign awlen=len[write_position];assign awvalid=av[write_position];
    assign wdata=wd[write_position];assign wvalid=wv[write_position];assign wlast=wl[write_position];
    assign wstrb=16'hffff;assign bready=br[write_position];assign fault={2{sticky_fault}};
    always @(posedge clk) begin
        if(!resetn) begin
            state<=IDLE;act_position<=0;write_position<=0;read_finished<=0;
            act_bytes[0]<=0;act_bytes[1]<=0;sticky_fault<=0;
        end else begin
            read_finished<=read_finished | reader_done;
            if((|(reader_done & reader_fault)) || (|lane_fault) || (|(writer_done & writer_fault))) sticky_fault<=1;
            case(state)
                IDLE: if(cmd_valid && cmd_ready) begin
                    activation_base[0]<=act0;activation_base[1]<=act1;matrix_base<=weight;
                    result_base[0]<=dst0;result_base[1]<=dst1;act_position<=0;write_position<=0;
                    act_bytes[0]<=0;act_bytes[1]<=0;sticky_fault<=0;state<=ACT_START;
                end
                ACT_START: begin state<=ACT;read_finished<=0;end
                ACT: begin
                    if(broadcast) act_bytes[act_position]<=act_bytes[act_position]+16;
                    if((&act_done) && (read_finished[0] || reader_done[0])) begin
                        if(act_position) state<=WGT_START;
                        else begin act_position<=1;state<=ACT_START;end
                    end
                end
                WGT_START: begin state<=WGT;read_finished<=0;end
                WGT: if((&rows_complete) && (&(read_finished | reader_done))) state<=WRITE_START;
                WRITE_START: state<=WRITE;
                WRITE: if(writer_done[write_position]) begin
                    if(write_position) state<=RETIRE;
                    else begin write_position<=1;state<=WRITE_START;end
                end
                RETIRE: if(retire_ready) state<=IDLE;
                default: state<=IDLE;
            endcase
        end
    end
endmodule
