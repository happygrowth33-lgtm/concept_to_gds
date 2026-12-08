module stream_top(
    input clk,resetn,start,input [1:0] mode,input [6:0] blocks,input [7:0] act_beats,
    input [16:0] rows,input [17:0] base_id,input valid,input [127:0] data,input beat_error,
    output ready,input result_ready,output result_valid,output [31:0] result,
    output [17:0] id,output [16:0] seen,output numeric_fault,transport_fault,
    output block_valid,dot_ready,block_last,
    input [271:0] raw_w,raw_a,input raw_last
);
    wire [1:0] br,rv,nf,tf;
    wire [31:0] bits[2];wire [17:0] ids[2];wire [16:0] counts[2];
    gemma_head_lane dense(.clk(clk),.resetn(resetn),.start(start),.rephase(1'b0),.blocks(blocks),
        .act_beats(act_beats),.rows(rows),.base_id(base_id),.beat_valid(valid && mode==0),
        .beat_ready(br[0]),.beat_data(data),.hidden_valid(1'b0),.hidden_index(6'd0),.hidden_block(272'd0),
        .score_valid(rv[0]),.score_id(ids[0]),.score_bits(bits[0]),.rows_seen(counts[0]),.numeric_fault(nf[0]),
        .best_id(),.best_bits(),.best_key());
    gemma_head_u_lane upper(.clk(clk),.resetn(resetn),.start(start),.blocks(blocks),.act_beats(act_beats),
        .rows(rows),.base_id(base_id),.beat_valid(valid && mode==1),.beat_ready(br[1]),.beat_data(data),
        .beat_error(beat_error),.transport_fault(tf[1]),.u_valid(rv[1]),.u_ready(result_ready),.u_id(ids[1]),
        .u_bits(bits[1]),.rows_seen(counts[1]),.numeric_fault(nf[1]),.best_id(),.best_bits(),.best_key());
    assign tf[0]=0;
    wire raw_ready,raw_valid;wire [31:0] raw_bits;
    gemma_q8_exact raw(.clk(clk),.rst(!resetn || start),.in_valid(valid && mode==2),.in_ready(raw_ready),
        .in_last(raw_last),.weight_block(raw_w),.activation_block(raw_a),.out_valid(raw_valid),
        .out_ready(result_ready),.out_f32(raw_bits));
    assign ready=mode==2 ? raw_ready : br[mode[0]];
    assign result_valid=mode==2 ? raw_valid : rv[mode[0]];
    assign result=mode==2 ? raw_bits : bits[mode[0]];
    assign id=ids[mode[0]];assign seen=counts[mode[0]];
    assign numeric_fault=nf[mode[0]];assign transport_fault=tf[mode[0]];
    assign block_valid=mode==0 ? dense.block_valid&&!dense.loading : upper.block_valid&&!upper.loading;
    assign dot_ready=mode==0 ? dense.dot_ready : upper.dot_ready;
    assign block_last=mode==0 ? dense.last_group : upper.last_group;
endmodule
