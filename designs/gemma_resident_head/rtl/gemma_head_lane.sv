module gemma_head_lane (
    input wire clk,resetn,start,rephase, input wire [6:0] blocks,input wire [7:0] act_beats,
    input wire [16:0] rows,input wire [17:0] base_id,
    input wire beat_valid, output wire beat_ready,input wire [127:0] beat_data,
    // A later FFN phase keeps the gearbox position and replaces the stored activation.
    input wire hidden_valid,input wire [5:0] hidden_index,input wire [271:0] hidden_block,
    output wire score_valid, output wire [17:0] score_id, output wire [31:0] score_bits,
    output reg [16:0] rows_seen, output reg numeric_fault,
    output reg [17:0] best_id, output reg [31:0] best_bits, output reg [31:0] best_key
);
    wire [271:0] block_data;
    wire block_valid,block_ready;
    pfl_fused_input unpack(.clk(clk),.resetn(resetn),.start(start),
        .blocks_per_activation(blocks),.beats_per_activation(act_beats),
        .beat_valid(beat_valid),.beat_ready(beat_ready),.beat_data(beat_data),
        .block_valid(block_valid),.block_ready(block_ready),.block_data(block_data),
        .activation_beats(),.weight_beats());
    reg loading;
    reg [5:0] group_index;
    wire last_group = {1'b0,group_index}+7'd1==blocks;
    reg [271:0] activation[0:63];
    wire dot_ready;
    assign block_ready=loading || dot_ready;
    wire take=block_ready && block_valid;
    gemma_q8_exact dot(.clk(clk),.rst(!resetn || start),
        .in_valid(block_valid && !loading),.in_ready(dot_ready),.in_last(last_group),
        .weight_block(block_data),.activation_block(activation[group_index]),
        .out_valid(score_valid),.out_ready(1'b1),.out_f32(score_bits));
    assign score_id=base_id+{1'b0,rows_seen};
    // Numeric order on finite IEEE-754 binary32, canonicalizing signed zero.
    wire [31:0] order_key = score_bits[30:0]==0 ? 32'h80000000 :
                             score_bits[31] ? ~score_bits : score_bits ^ 32'h80000000;
    always @(posedge clk) begin
        if (!resetn || start) begin
            loading<=1;group_index<=0;rows_seen<=0;numeric_fault<=0;
            best_id<=0;best_bits<=0;best_key<=0;
        end else begin
            if (take) begin
                if (block_data[14:10]==5'h1f) numeric_fault<=1;
                if (last_group) begin group_index<=0;loading<=0;end
                else group_index<=group_index+1'b1;
            end
            if (score_valid) begin
                if (score_bits[30:23]==8'hff || rows_seen>=rows) numeric_fault<=1;
                if (rows_seen==0 || order_key>best_key) begin
                    best_id<=score_id;best_bits<=score_bits;best_key<=order_key;
                end
                rows_seen<=rows_seen+1'b1;
            end
            if (rephase) begin
                if (group_index!=0 || score_valid) numeric_fault<=1;
                rows_seen<=0;
            end
        end
    end
    // One write port: the command stream while loading, otherwise the GEGLU result.
    wire store_stream=resetn && !start && take && loading;
    always @(posedge clk)
        if (store_stream || hidden_valid) activation[store_stream ? group_index : hidden_index]<=store_stream ? block_data : hidden_block;
endmodule
