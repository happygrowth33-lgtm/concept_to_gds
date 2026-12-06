// Fix2 three-beat fixed-tap assembler behind Fix1's block-level interface.
// Input open/close counts follow Fix1. A completed block is visible during
// the first cycle following its final input beat, as in Fix2.
module ffn_gearbox34 (
    input  wire         clk,
    input  wire         resetn,
    input  wire         start,
    input  wire [31:0]  rows,
    input  wire         s_valid,
    output wire         s_ready,
    input  wire [127:0] s_data,
    output wire         out_valid,
    output wire [271:0] out_block,
    output wire [4:0]   out_index,
    output reg          out_act,
    output wire         out_last,
    output reg  [31:0]  beats_in
);
    localparam ACT_LAST = 7'd42;
    localparam PAIR_LAST = 7'd84;
    reg in_open, in_act;
    reg [6:0] position;
    reg [31:0] remaining;
    reg [4:0] block_index;

    // Eight 34-byte blocks fill seventeen 16-byte beats. Complete stores
    // the selected constant tap corresponding to the last accepted beat.
    reg [127:0] oldest, middle, newest;
    reg [16:0] beat_phase;
    reg [7:0] complete;
    wire [383:0] window = {newest, middle, oldest};
    assign s_ready = in_open;
    wire accept = s_valid && s_ready;
    assign out_valid = |complete;
    assign out_index = block_index;
    assign out_last = block_index == 5'd19;

    genvar bit_number;
    generate for (bit_number = 0; bit_number < 272; bit_number = bit_number + 1) begin : slice_bit
        wire [7:0] taps;
        genvar offset;
        for (offset = 0; offset < 8; offset = offset + 1) begin : tap
            assign taps[offset] = complete[offset] && window[16 * offset + bit_number];
        end
        assign out_block[bit_number] = |taps;
    end endgenerate

    always @(posedge clk) begin
        if (!resetn) begin
            in_open <= 1'b0;
            in_act <= 1'b0;
            position <= 7'd0;
            remaining <= 32'd0;
            block_index <= 5'd0;
            beat_phase <= 17'b1;
            complete <= 8'd0;
            out_act <= 1'b0;
            beats_in <= 32'd0;
        end else begin
            complete <= 8'd0;
            if (out_valid)
                block_index <= out_last ? 5'd0 : block_index + 5'd1;

            if (start) begin
                in_open <= 1'b1;
                in_act <= 1'b1;
                position <= 7'd0;
                remaining <= rows;
                block_index <= 5'd0;
                beat_phase <= 17'b1;
                beats_in <= 32'd0;
            end else if (accept) begin
                oldest <= middle;
                middle <= newest;
                newest <= s_data;
                complete <= {beat_phase[16], beat_phase[14], beat_phase[12], beat_phase[10],
                             beat_phase[8], beat_phase[6], beat_phase[4], beat_phase[2]};
                out_act <= in_act;
                beat_phase <= {beat_phase[15:0], beat_phase[16]};
                position <= position + 7'd1;
                beats_in <= beats_in + 32'd1;
                if (in_act) begin
                    if (position == ACT_LAST) begin
                        in_act <= 1'b0;
                        position <= 7'd0;
                        beat_phase <= 17'b1;
                        if (remaining == 0)
                            in_open <= 1'b0;
                    end
                end else begin
                    if (position == PAIR_LAST)
                        position <= 7'd0;
                    if (position == ACT_LAST || position == PAIR_LAST) begin
                        remaining <= remaining - 32'd1;
                        if (remaining == 32'd1)
                            in_open <= 1'b0;
                    end
                end
            end
        end
    end
endmodule
