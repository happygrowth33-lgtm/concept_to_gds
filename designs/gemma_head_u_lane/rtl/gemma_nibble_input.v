`timescale 1ns / 1ps
`default_nettype none
// Adapt 128-bit beats to records: 34-byte activation blocks first, then
// 18-byte high-plane blocks (scale and 32 high nibbles). Structure of
// pfl_fused_input with a record length that depends on the phase.
module gemma_nibble_input (
    input wire clk, resetn, start,
    input wire [6:0] blocks_per_activation, input wire [7:0] beats_per_activation,
    input wire beat_valid, output wire beat_ready, input wire [127:0] beat_data,
    output wire block_valid, input wire block_ready, output wire [271:0] block_data,
    output wire block_is_activation,
    output reg [31:0] activation_beats, output reg [31:0] weight_beats
);
    reg loading_activation;
    reg [6:0] activation_blocks;
    reg [511:0] bytes;
    reg [6:0] count;
    wire [6:0] need = loading_activation ? 7'd34 : 7'd18;
    wire eject = block_valid && block_ready;
    wire last_activation = loading_activation && activation_blocks + 7'd1 == blocks_per_activation && eject;
    wire [6:0] remain = eject ? count - need : count;
    wire [511:0] remaining = !eject ? bytes : loading_activation ? bytes >> 272 : bytes >> 144;
    assign beat_ready = remain <= 7'd48 && (!loading_activation || activation_beats < {24'd0,beats_per_activation});
    wire accept = beat_valid && beat_ready;
    assign block_valid = count >= need;
    assign block_data = bytes[271:0];
    assign block_is_activation = loading_activation;

    always @(posedge clk) begin
        if (!resetn || start) begin
            loading_activation <= 1;
            activation_blocks <= 0;
            bytes <= 0;
            count <= 0;
            activation_beats <= 0;
            weight_beats <= 0;
        end else begin
            if (accept) begin
                if (loading_activation)
                    activation_beats <= activation_beats + 1'b1;
                else
                    weight_beats <= weight_beats + 1'b1;
            end
            if (last_activation) begin
                // Discard activation slot padding before admitting the first weight beat.
                loading_activation <= 0;
                bytes <= 0;
                count <= 0;
            end else begin
                if (loading_activation && eject)
                    activation_blocks <= activation_blocks + 1'b1;
                if (eject || accept) begin
                    bytes <= accept ? remaining | ({384'd0, beat_data} << {remain[5:0], 3'd0}) : remaining;
                    count <= accept ? remain + 7'd16 : remain;
                end
            end
        end
    end
endmodule
`default_nettype wire
