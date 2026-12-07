module gemma_head_lane #(parameter integer ROWS=65536, BASE_ID=0)(
    input wire clk,resetn,start,
    input wire beat_valid, output wire beat_ready,input wire [127:0] beat_data,
    output wire score_valid, output wire [17:0] score_id, output wire [31:0] score_bits,
    output reg [16:0] rows_seen, output reg numeric_fault,
    output reg [17:0] best_id, output reg [31:0] best_bits, output reg [31:0] best_key
);
    wire [271:0] block_data;
    wire block_valid,block_ready;
    pfl_fused_input unpack(.clk(clk),.resetn(resetn),.start(start),
        .blocks_per_activation(7'd20),.beats_per_activation(8'd43),
        .beat_valid(beat_valid),.beat_ready(beat_ready),.beat_data(beat_data),
        .block_valid(block_valid),.block_ready(block_ready),.block_data(block_data),
        .activation_beats(),.weight_beats());
    reg loading;
    reg [4:0] group_index;
    reg [271:0] activation[0:19];
    wire dot_ready;
    assign block_ready=loading || dot_ready;
    wire take=block_ready && block_valid;
    gemma_q8_exact dot(.clk(clk),.rst(!resetn || start),
        .in_valid(block_valid && !loading),.in_ready(dot_ready),.in_last(group_index==19),
        .weight_block(block_data),.activation_block(activation[group_index]),
        .out_valid(score_valid),.out_ready(1'b1),.out_f32(score_bits));
    assign score_id=BASE_ID[17:0]+{1'b0,rows_seen};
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
                if (loading) activation[group_index]<=block_data;
                if (group_index==19) begin group_index<=0;loading<=0;end
                else group_index<=group_index+1'b1;
            end
            if (score_valid) begin
                if (score_bits[30:23]==8'hff || rows_seen>=ROWS) numeric_fault<=1;
                if (rows_seen==0 || order_key>best_key) begin
                    best_id<=score_id;best_bits<=score_bits;best_key<=order_key;
                end
                rows_seen<=rows_seen+1'b1;
            end
        end
    end
endmodule
