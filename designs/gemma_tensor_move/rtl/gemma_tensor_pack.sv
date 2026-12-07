`default_nettype none
// Block input last belongs to the final scalar of a 32-scalar block.
module gemma_tensor_pack(
    input wire clk, reset, input wire scalar_valid, output wire scalar_ready,
    input wire [31:0] scalar_data, input wire scalar_last,
    output wire block_valid, input wire block_ready,
    output wire [271:0] block_data, output reg block_last, block_error
);
    `include "ffn_numeric.svh"
    localparam LOAD=0, SCALE=1, WAIT_SCALE=2, INV=3, WAIT_INV=4,
               FETCH=5, MULTIPLY=6, CODE=7, SEND=8;
    reg [3:0] state;
    reg [4:0] lane;
    reg [31:0] values[0:31], maximum, divisor, inverse, sample, scaled;
    reg [255:0] codes;
    reg [15:0] d;
    wire [31:0] quotient;
    wire divided;
    ffn_div div(.clk(clk),.resetn(!reset),.start(state==SCALE || state==INV),
        .a(state==SCALE ? maximum : 32'h3f800000),
        .b(state==SCALE ? 32'h42fe0000 : divisor),.result(quotient),.done(divided));
    assign scalar_ready=!reset && state==LOAD;
    assign block_valid=!reset && state==SEND;
    assign block_data={codes,d};
    always @(posedge clk) begin
        if(reset) begin state<=LOAD; lane<=0; maximum<=0; block_error<=0; end
        else case(state)
            LOAD: if(scalar_valid) begin
                values[lane]<=scalar_data;
                if(scalar_data[30:0]>maximum) maximum<={1'b0,scalar_data[30:0]};
                if(scalar_data[30:23]==255 || (scalar_last && lane!=31)) block_error<=1;
                lane<=lane+1'b1;
                if(lane==31) begin block_last<=scalar_last; state<=SCALE; end
            end
            SCALE: begin
                if(maximum!=0 && maximum<32'h0d800000) block_error<=1; // scale divider normal range
                state<=WAIT_SCALE;
            end
            WAIT_SCALE: if(divided) begin
                d<=fp_half(quotient); divisor<=quotient;
                if(quotient>=32'h477ff000) block_error<=1;
                if(maximum==0) begin codes<=0; state<=SEND; end
                else state<=INV;
            end
            INV: state<=WAIT_INV;
            WAIT_INV: if(divided) begin inverse<=quotient; state<=FETCH; end
            FETCH: begin sample<=values[lane]; state<=MULTIPLY; end
            MULTIPLY: begin scaled<=fp_mul(sample,inverse); state<=CODE; end
            CODE: begin
                codes[8*lane+:8]<=fp_code(scaled); lane<=lane+1'b1;
                state<=lane==31 ? SEND : FETCH;
            end
            SEND: if(block_ready) begin maximum<=0; block_error<=0; state<=LOAD; end
            default: begin block_error<=1; state<=SEND; end
        endcase
    end
endmodule

// Contiguous little-endian 34-byte blocks to 128-bit DMA writes, zero tail padding.
module gemma_q8_to_dma(
    input wire clk, reset,
    input wire block_valid, output wire block_ready, input wire [271:0] block_data,
    input wire block_last, output wire word_valid, input wire word_ready,
    output wire [127:0] word_data, output wire word_last
);
    reg [383:0] buffer;
    reg [5:0] bytes;
    reg ending;
    assign block_ready=!reset && bytes<16 && !ending;
    assign word_valid=!reset && (bytes>=16 || ending);
    assign word_data=buffer[127:0];
    assign word_last=ending && bytes<=16;
    always @(posedge clk) begin
        if(reset) begin buffer<=0; bytes<=0; ending<=0; end
        else if(block_valid && block_ready) begin
            buffer<=buffer | ({112'b0,block_data}<<(bytes*8));
            bytes<=bytes+34; ending<=block_last;
        end else if(word_valid && word_ready) begin
            buffer<=buffer>>128;
            if(word_last) begin ending<=0; bytes<=0; end
            else bytes<=bytes-16;
        end
    end
endmodule

module gemma_q40_to_float(input wire [63:0] in_data, output wire [31:0] out_data);
    `include "ffn_numeric.svh"
    assign out_data=q40_fp(in_data);
endmodule
`default_nettype wire
