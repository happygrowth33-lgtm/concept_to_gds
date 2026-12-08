module gemma_paired_head (
    input wire clk,resetn,cmd_valid,pair_mode,input wire [15:0] position,epoch,input wire [9:0] index,input wire [7:0] opcode,input wire [31:0] width,rows,
    input wire [31:0] act0,act1,weight,down_weight,dst0,dst1,
    output wire cmd_ready,retire_valid,input wire retire_ready,output wire [1:0] fault,
    output wire [63:0] logical_read,logical_write,
    output wire [127:0] araddr, output wire [31:0] arlen, output wire [3:0] arvalid,
    input wire [3:0] arready, input wire [511:0] rdata,input wire [3:0] rlast,rvalid,output wire [3:0] rready,
    output wire [31:0] awaddr,output wire [7:0] awlen,output wire awvalid,input wire awready,
    output wire [127:0] wdata, output wire [15:0] wstrb, output wire wvalid,wlast, input wire wready,
    input wire [7:0] rresp,input wire [1:0] bresp,input wire bvalid,output wire bready,output wire [1:0] read_phase,output wire agreement_error,
    output wire [3:0] score_valid[2], output wire [1:0] phase_out[2],
    output wire [17:0] row_id[2][4], output wire [31:0] row_value[2][4],
    output wire hidden_valid[2], output wire [5:0] hidden_index[2], output wire [271:0] hidden[2],
    output wire product_valid[2], output wire [31:0] product[2], output wire [1:0] individual_retire,
    output wire [15:0] retired_position[2], retired_epoch[2], output wire [9:0] retired_index[2]
);
    localparam IDLE=0, ACT_START=1, ACT=2, WGT_START=3, WGT=4,
               WRITE_START=5, WRITE=6, RETIRE=7, REPHASE=8, GEGLU=9;
    reg [3:0] state;
    reg [1:0] phase;
    reg [1:0] finished;
    reg [15:0] base_position;
    reg [31:0] down_base;
    wire [3:0] raw_score_valid,score_position;
    wire [1:0] hidden_we,bridges_done,bridges_fault;
    reg fused;
    reg [6:0] activation_blocks;
    reg [7:0] activation_beats;
    reg [11:0] output_rows;
    reg [31:0] shard_bytes;
    reg [15:0] job_epoch;
    reg [9:0] job_index;
    wire is_down=fused && phase==2;
    wire [6:0] blocks=is_down ? 7'd64 : activation_blocks;
    wire final_phase=!fused || is_down;
    wire shape_ok=(opcode==17 && width==640 && rows==640) ||
        (opcode==16 && ((width==640 && (rows==256 || rows==1024)) || (width==1024 && rows==640)));
    // All exclusive ends use 33 bits. Subtraction modulo 32 cannot admit a wrapped range.
    function automatic [32:0] end_at(input [31:0] base, input [31:0] length);
        end_at={1'b0,base}+{1'b0,length};
    endfunction
    function automatic disjoint(input [31:0] a,an,b,bn);
        disjoint=end_at(a,an)<={1'b0,b} || end_at(b,bn)<={1'b0,a};
    endfunction
    function automatic span_ok(input [31:0] base, length);
        span_ok=base[3:0]==0 && end_at(base,length)<=33'h080000000;
    endfunction
    wire [31:0] activation_size=width==1024 ? 1088 : 688;
    wire [31:0] matrix_size=opcode==17 ? 2785280 : rows==256 ? 174080 : 696320;
    wire [31:0] out_size=rows<<2;
    wire [31:0] output_base[0:1];
    assign output_base[0]=dst0;assign output_base[1]=dst1;
    wire [1:0] safe_output;
    for(genvar k=0;k<2;k=k+1) begin: spans
        wire [31:0] base=output_base[k];
        assign safe_output[k]=span_ok(base,out_size) && disjoint(base,out_size,act0,activation_size) &&
            disjoint(base,out_size,act1,activation_size) && disjoint(base,out_size,weight,matrix_size) &&
            (opcode!=17 || disjoint(base,out_size,down_weight,1392640));
    end
    wire legal=shape_ok && (&safe_output) && disjoint(dst0,out_size,dst1,out_size) &&
        span_ok(act0,activation_size) && span_ok(act1,activation_size) && span_ok(weight,matrix_size) &&
        disjoint(act0,activation_size,weight,matrix_size) && disjoint(act1,activation_size,weight,matrix_size) &&
        (opcode!=17 || (span_ok(down_weight,1392640) && disjoint(weight,matrix_size,down_weight,1392640) &&
        disjoint(act0,activation_size,down_weight,1392640) && disjoint(act1,activation_size,down_weight,1392640)));
    wire [11:0] rows_per_port=fused && !is_down ? 12'd512 : output_rows>>2;
    assign individual_retire=finished;
    reg act_position,write_position;
    reg [31:0] matrix_base,activation_base[0:1],result_base[0:1];
    wire act_phase=state==ACT || state==ACT_START;
    assign cmd_ready=resetn && state==IDLE && pair_mode;
    assign retire_valid=resetn && state==RETIRE;
    assign read_phase=act_phase ? {1'b0,act_position} : 2'd2;
    assign agreement_error=0;
    wire [3:0] lane_ready,act_done,stream_valid,reader_done,reader_fault,lane_fault,rows_complete;
    reg [3:0] read_finished;
    reg sticky_fault;
    wire [3:0] read_protocol_fault;
    wire active_read=state==WGT || state==ACT;
    wire cancel_read=active_read && (sticky_fault || (|read_protocol_fault) ||
        (|(reader_fault & reader_done)) || (|lane_fault));
    wire broadcast=state==ACT && !cancel_read && stream_valid[0] && (&lane_ready);
    wire [127:0] stream[0:3];
    wire [67:0] local_row;
    wire [127:0] scores;
    reg [31:0] weight_bytes[0:3],act_bytes[0:1];
    for(genvar p=0;p<4;p=p+1) begin: ports
        wire consume=state==ACT ? (p==0 && (cancel_read || (&lane_ready))) : state==WGT && (cancel_read || lane_ready[p]);
        kv_hp_reader #(.ENABLE_CANCEL(1)) reader(.clk,.resetn,.cancel(cancel_read),.protocol_error(read_protocol_fault[p]),
            .start(state==WGT_START || (p==0 && state==ACT_START)),
            .base_addr(act_phase ? activation_base[act_position] : matrix_base+p*shard_bytes),
            .length_bytes(act_phase ? {20'b0,activation_beats,4'b0} : shard_bytes),.busy(),.done(reader_done[p]),.fault(reader_fault[p]),
            .stream_valid(stream_valid[p]),.stream_ready(consume),.stream_data(stream[p]),
            .m_axi_araddr(araddr[32*p+:32]),.m_axi_arlen(arlen[8*p+:8]),.m_axi_arsize(),.m_axi_arburst(),
            .m_axi_arvalid(arvalid[p]),.m_axi_arready(arready[p]),.m_axi_rdata(rdata[128*p+:128]),
            .m_axi_rresp(rresp[2*p+:2]),.m_axi_rlast(rlast[p]),.m_axi_rvalid(rvalid[p]),.m_axi_rready(rready[p]));

        gemma_paired_lane lane(.clk,.resetn,.act_start(state==ACT_START),.act_phase,.act_position,.rephase(state==REPHASE),.blocks,.activation_blocks,.activation_beats,.shard_rows(rows_per_port),
            .hidden_valid(hidden_we),.hidden_index,.hidden_block(hidden),
            .beat_valid(broadcast || (state==WGT && !cancel_read && stream_valid[p])),.beat_data(state==ACT ? stream[0] : stream[p]),
            .beat_ready(lane_ready[p]),.activation_done(act_done[p]),.score_valid(raw_score_valid[p]),
            .score_position(score_position[p]),.score_data(scores[32*p+:32]),.row(local_row[17*p+:17]),
            .fault(lane_fault[p]),.dot_ready_for_input(),.slot_taken());
        assign rows_complete[p]=local_row[17*p+:17]==rows_per_port;
        always @(posedge clk)
            if(!resetn || (cmd_valid && cmd_ready)) weight_bytes[p]<=0;
            else if(state==WGT && stream_valid[p] && consume) weight_bytes[p]<=weight_bytes[p]+16;
    end
    wire [31:0] shared_bytes=weight_bytes[0]+weight_bytes[1]+weight_bytes[2]+weight_bytes[3];
    wire [1:0] writer_done,writer_fault,av,wv,wl,br;
    wire [31:0] wa[0:1];wire [7:0] len[0:1];wire [127:0] wd[0:1];
    for(genvar h=0;h<2;h=h+1) begin: destinations
        assign phase_out[h]=phase;
        assign retired_position[h]=base_position+16'(h);
        assign retired_epoch[h]=job_epoch;
        assign retired_index[h]=job_index;
        assign score_valid[h]=raw_score_valid & (h==0 ? ~score_position : score_position);
        for(genvar p=0;p<4;p=p+1) begin: trace_slices
            assign row_id[h][p]=p*rows_per_port+local_row[17*p+:17];
            assign row_value[h][p]=scores[32*p+:32];
        end
        gemma_ffn_pairs pairs(.clk,.resetn,.clear(cmd_valid && cmd_ready),
            .capture_gate(fused && state==WGT && phase==0),.capture_up(fused && state==WGT && phase==1),
            .score_valid(score_valid[h]),.local_row,.score_data(scores),
            .run(phase==1 && (state==WGT || state==GEGLU)),.commit(state==GEGLU),
            .hidden_valid(hidden_we[h]),.hidden_index(hidden_index[h]),.hidden_block(hidden[h]),
            .done(bridges_done[h]),.fault(bridges_fault[h]));
        assign hidden_valid[h]=hidden_we[h];
        assign product_valid[h]=pairs.bridge.state==4'd3;
        assign product[h]=pairs.bridge.product;
        assign logical_read[32*h+:32]=act_bytes[h]+shared_bytes;
        gemma_body_writer writer(.clk,.resetn,.capture(state==WGT && final_phase),.start(state==WRITE_START && write_position==h),
            .dest(result_base[h]),.rows(output_rows),.shard_rows(output_rows>>2),
            .score_valid(score_valid[h]),.local_row,
            .score_data(scores),.done(writer_done[h]),.error(writer_fault[h]),.bytes(logical_write[32*h+:32]),
            .awaddr(wa[h]),.awlen(len[h]),.awvalid(av[h]),.awready(awready && write_position==h),
            .wdata(wd[h]),.wlast(wl[h]),.wvalid(wv[h]),.wready(wready && write_position==h),
            .bready(br[h]),.bvalid(bvalid && write_position==h),.bresp(bresp));
    end
    assign awaddr=wa[write_position];assign awlen=len[write_position];assign awvalid=av[write_position];
    assign wdata=wd[write_position];assign wvalid=wv[write_position];assign wlast=wl[write_position];
    assign wstrb=16'hffff;assign bready=br[write_position];assign fault={2{sticky_fault}} & ~finished;
    always @(posedge clk) begin
        if(!resetn) begin
            state<=IDLE;phase<=0;finished<=0;base_position<=0;down_base<=0;act_position<=0;write_position<=0;read_finished<=0;
            act_bytes[0]<=0;act_bytes[1]<=0;sticky_fault<=0;
        end else begin
            read_finished<=read_finished | reader_done;
            if(cancel_read || (state==GEGLU && |bridges_fault) || (state==WRITE && |(writer_done & writer_fault))) sticky_fault<=1;
            case(state)
                IDLE: if(cmd_valid && cmd_ready) begin
                    fused<=opcode==17;job_epoch<=epoch;job_index<=index;output_rows<=rows[11:0];
                    activation_blocks<=width==1024 ? 7'd32 : 7'd20;
                    activation_beats<=width==1024 ? 8'd68 : 8'd43;
                    shard_bytes<=opcode==17 ? 32'd348160 : rows==256 ? 32'd43520 : 32'd174080;
                    finished<=0;phase<=0;base_position<=position;down_base<=down_weight;
                    activation_base[0]<=act0;activation_base[1]<=act1;matrix_base<=weight;
                    result_base[0]<=dst0;result_base[1]<=dst1;act_position<=0;write_position<=0;
                    act_bytes[0]<=0;act_bytes[1]<=0;sticky_fault<=!legal;state<=legal ? ACT_START : RETIRE;
                end
                ACT_START: begin state<=ACT;read_finished<=0;end
                ACT: begin
                    if(broadcast) act_bytes[act_position]<=act_bytes[act_position]+16;
                    if((read_finished[0] || reader_done[0]) && cancel_read) state<=RETIRE;
                    else if((&act_done) && (read_finished[0] || reader_done[0])) begin
                        if(act_position) state<=WGT_START;
                        else begin act_position<=1;state<=ACT_START;end
                    end
                end
                WGT_START: begin state<=WGT;read_finished<=0;end
                WGT: if((&(read_finished | reader_done)) && (sticky_fault || (|(reader_done & reader_fault)) || (|lane_fault))) state<=RETIRE;
                else if((&rows_complete) && (&(read_finished | reader_done))) begin
                    if(!fused) state<=WRITE_START;
                    else
                    case(phase)
                        0: begin matrix_base<=matrix_base+32'd1392640;state<=REPHASE;end
                        1: state<=GEGLU;
                        2: state<=WRITE_START;
                        default: state<=IDLE;
                    endcase
                end
                GEGLU: if(|bridges_fault) state<=RETIRE;
                else if(&bridges_done) begin matrix_base<=down_base;state<=REPHASE;end
                REPHASE: begin phase<=phase+1'b1;state<=WGT_START;end
                WRITE_START: state<=WRITE;
                WRITE: if(writer_done[write_position]) begin
                    finished[write_position]<=!writer_fault[write_position];
                    if(write_position || writer_fault[write_position]) state<=RETIRE;
                    else begin write_position<=1;state<=WRITE_START;end
                end
                RETIRE: if(retire_ready) begin finished<=0;state<=IDLE;end
                default: state<=IDLE;
            endcase
        end
    end
endmodule
