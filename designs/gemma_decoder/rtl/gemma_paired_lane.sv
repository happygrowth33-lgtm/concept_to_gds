// Consume one padded activation stream, restart the same gearbox for the second,
// then continue directly into the contiguous weight stream.
module gemma_paired_lane(
    input wire clk,resetn,act_start,act_phase,act_position,
    input wire rephase,input wire [6:0] blocks,activation_blocks,input wire [7:0] activation_beats,input wire [11:0] shard_rows,input wire [1:0] hidden_valid,
    input wire [5:0] hidden_index[2],input wire [271:0] hidden_block[2],
    input wire beat_valid,input wire [127:0] beat_data,output wire beat_ready,
    output reg activation_done,output wire score_valid,score_position,
    output wire [31:0] score_data,output reg [16:0] row,
    output reg fault, output wire dot_ready_for_input,slot_taken
);
    wire [271:0] block_data;
    wire block_valid, dot_ready;
    reg position;
    reg [5:0] group_index;
    wire last_group={1'b0,group_index}+7'd1==blocks;
    wire block_advance=act_phase || (dot_ready && position);
    pfl_fused_input gearbox(.clk,.resetn,.start(act_start),.blocks_per_activation(activation_blocks),
        .beats_per_activation(activation_beats),.beat_valid,.beat_data,.beat_ready,.block_valid,
        .block_ready(block_advance),.block_data,.activation_beats(),.weight_beats());
    reg [271:0] activations[0:1][0:63];
    for(genvar h=0;h<2;h=h+1) begin: activation_store
        wire act_take=resetn && !act_start && act_phase && act_position==h && block_valid && block_advance;
        always @(posedge clk)
            if(act_take || hidden_valid[h])
                activations[h][act_take ? group_index : hidden_index[h]]<=act_take ? block_data : hidden_block[h];
    end
    assign dot_ready_for_input=dot_ready;
    assign slot_taken=block_valid && !act_phase && dot_ready;
    gemma_paired_dot core(.clk,.rst(!resetn || act_start),.in_valid(block_valid && !act_phase),
        .in_ready(dot_ready),.in_last(last_group && position),.in_position(position),
        .weight_block(block_data),.activation_block(activations[position][group_index]),
        .out_valid(score_valid),.out_ready(1'b1),.out_position(score_position),.out_f32(score_data));
    always @(posedge clk) begin
        if (!resetn || act_start) begin
            group_index<=0;position<=0;row<=0;activation_done<=0;fault<=0;
        end else begin
            if(rephase) begin
                row<=0;
                if(group_index!=0 || position || score_valid) fault<=1;
            end
            if(slot_taken) position<=~position;
            if(block_valid && block_advance) begin
                if (block_data[14:10]==5'h1f) fault<=1;

                if (last_group) begin
                    group_index<=0;
                    if(act_phase) activation_done<=1;
                end else group_index<=group_index+1'b1;
            end
            if(score_valid) begin
                if(row>=shard_rows || score_data[30:23]==8'hff) fault<=1;
                if(score_position) row<=row+1'b1;
            end
        end
    end
endmodule
