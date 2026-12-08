// First pass of the two-pass LM head for one port: an upper bound U of every
// row's exact score from the high nibble of each weight. See ../spec.md.
// The bound is the unmodified exact kernel on the weights {h, fill}: the low
// nibble is filled with ones where that makes the lane sum's contribution
// largest (smallest when the block's scale product is negative).
module gemma_head_u_lane (
    input wire clk,resetn,start, input wire [6:0] blocks,input wire [7:0] act_beats,
    input wire [16:0] rows,input wire [17:0] base_id,
    input wire beat_valid, output wire beat_ready,input wire [127:0] beat_data,
    // Read response error of the burst this beat belongs to; sticky once an accepted beat carries it.
    input wire beat_error, output reg transport_fault,
    output wire u_valid, input wire u_ready, output wire [17:0] u_id, output wire [31:0] u_bits,
    output reg [16:0] rows_seen, output reg numeric_fault,
    output reg [17:0] best_id, output reg [31:0] best_bits, output reg [31:0] best_key
);
    wire [271:0] block_data;
    wire block_valid,block_ready,loading;
    gemma_nibble_input unpack(.clk(clk),.resetn(resetn),.start(start),
        .blocks_per_activation(blocks),.beats_per_activation(act_beats),
        .beat_valid(beat_valid),.beat_ready(beat_ready),.beat_data(beat_data),
        .block_valid(block_valid),.block_ready(block_ready),.block_data(block_data),
        .block_is_activation(loading),.activation_beats(),.weight_beats());
    reg [5:0] group_index;
    wire last_group = {1'b0,group_index}+7'd1==blocks;
    reg [271:0] activation[0:63];
    wire [271:0] act = activation[group_index];
    // U-4: which end of each lane sum is the upper bound.
    wire flip = block_data[15]^act[15];
    wire [271:0] bound_block;
    assign bound_block[15:0] = block_data[15:0];
    genvar i;
    for (i=0; i<32; i=i+1) begin: expand
        assign bound_block[16+i*8 +: 8] = {block_data[16+i*4 +: 4],{4{~(act[16+i*8+7]^flip)}}};
    end
    wire dot_ready;
    assign block_ready=loading || dot_ready;
    wire take=block_ready && block_valid;
    gemma_q8_exact dot(.clk(clk),.rst(!resetn || start),
        .in_valid(block_valid && !loading),.in_ready(dot_ready),.in_last(last_group),
        .weight_block(bound_block),.activation_block(act),
        .out_valid(u_valid),.out_ready(u_ready),.out_f32(u_bits));
    assign u_id=base_id+{1'b0,rows_seen};
    wire score_take=u_valid && u_ready;
    // Numeric order on finite IEEE-754 binary32, canonicalizing signed zero.
    wire [31:0] order_key = u_bits[30:0]==0 ? 32'h80000000 :
                             u_bits[31] ? ~u_bits : u_bits ^ 32'h80000000;
    always @(posedge clk) begin
        if (!resetn || start) begin
            group_index<=0;rows_seen<=0;numeric_fault<=0;transport_fault<=0;
            best_id<=0;best_bits<=0;best_key<=0;
        end else begin
            if (beat_valid && beat_ready && beat_error) transport_fault<=1;
            if (take) begin
                if (block_data[14:10]==5'h1f) numeric_fault<=1;
                if (last_group) group_index<=0;
                else group_index<=group_index+1'b1;
            end
            if (score_take) begin
                if (u_bits[30:23]==8'hff || rows_seen>=rows) numeric_fault<=1;
                if (rows_seen==0 || order_key>best_key) begin
                    best_id<=u_id;best_bits<=u_bits;best_key<=order_key;
                end
                rows_seen<=rows_seen+1'b1;
            end
        end
    end
    always @(posedge clk)
        if (resetn && !start && take && loading) activation[group_index]<=block_data;
endmodule
