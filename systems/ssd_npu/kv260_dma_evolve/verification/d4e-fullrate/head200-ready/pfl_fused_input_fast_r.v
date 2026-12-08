`timescale 1ns / 1ps
`default_nettype none
// Drop-in for pfl_fused_input: 128-bit beats to native 34-byte records, same ports.
//
// A beat is 16 bytes and a record 34, so a record starts at an even byte offset inside a beat:
// one of 8 alignments. Beats are kept whole in a four-word queue whose oldest word is word 0.
// A record is always inside words 0..2 (offset + 34 <= 48), so it is one 8:1 selection on the
// registered offset. Taking a record drops two words, or three when the offset wraps from 14 to 0.
// Nothing is shifted by a variable byte count, and beat_ready is a register.
// This version also registers the record: block_valid and block_data are register outputs.
//
// Same stream behaviour as the original: the same records in the same order, and the same beat
// counters after the same beats. The clock on which a beat or record moves can differ.
module pfl_fused_input_fast_r (
    input wire clk, resetn, start,
    input wire [6:0] blocks_per_activation, input wire [7:0] beats_per_activation,
    input wire beat_valid, output wire beat_ready, input wire [127:0] beat_data,
    output wire block_valid, input wire block_ready, output wire [271:0] block_data,
    output reg [31:0] activation_beats, output reg [31:0] weight_beats
);
    reg loading_activation;
    reg [6:0] activation_blocks;
    reg [127:0] word [0:3];
    reg [2:0] words;                 // 0..4 whole beats held
    reg [2:0] offset;                // record start inside word 0, in units of 2 bytes
    reg ready_q;
    assign beat_ready = ready_q;
    reg out_valid;
    reg [271:0] out_data;
    assign block_valid = out_valid;
    wire record_ready = words >= 3'd3;
    wire [383:0] window = {word[2], word[1], word[0]};
    assign block_data = out_data;

    // 'eject' is the move of a record from the queue into the output register.
    wire eject = record_ready && (!out_valid || block_ready);
    wire accept = beat_valid && ready_q;
    wire last_activation = loading_activation && activation_blocks + 7'd1 == blocks_per_activation && eject;
    wire [1:0] drop = !eject ? 2'd0 : offset == 3'd7 ? 2'd3 : 2'd2;
    wire [2:0] kept = words - {1'b0, drop};
    // State after this clock, used only to register beat_ready.
    wire [2:0] words_next = last_activation ? 3'd0 : kept + {2'd0, accept};
    wire loading_next = loading_activation && !last_activation;
    wire [31:0] activation_next = activation_beats + {31'd0, accept && loading_activation};
    integer i;
    always @(posedge clk) begin
        if (!resetn || start) begin
            loading_activation <= 1;
            activation_blocks <= 0;
            words <= 0;
            offset <= 0;
            activation_beats <= 0;
            weight_beats <= 0;
            ready_q <= 0;
            out_valid <= 0;
        end else begin
            if (eject) begin out_valid <= 1; out_data <= window[{offset, 4'd0} +: 272]; end
            else if (block_ready) out_valid <= 0;
            // A beat is taken only with room for it: at most three words may be held when ready.
            ready_q <= words_next <= 3'd3 && (!loading_next || activation_next < {24'd0, beats_per_activation});
            if (accept) begin
                if (loading_activation) activation_beats <= activation_beats + 1'b1;
                else weight_beats <= weight_beats + 1'b1;
            end
            if (last_activation) begin
                // Discard activation slot padding before admitting the first weight beat.
                loading_activation <= 0;
                words <= 0;
                offset <= 0;
            end else begin
                if (loading_activation && eject) activation_blocks <= activation_blocks + 1'b1;
                if (eject) offset <= offset + 3'd1;
                words <= words_next;
                for (i = 0; i < 4; i = i + 1) begin
                    if (accept && kept == i) word[i] <= beat_data;
                    else if (drop == 2'd2 && i < 2) word[i] <= word[i + 2];
                    else if (drop == 2'd3 && i < 1) word[i] <= word[i + 3];
                end
            end
        end
    end
endmodule
`default_nettype wire
