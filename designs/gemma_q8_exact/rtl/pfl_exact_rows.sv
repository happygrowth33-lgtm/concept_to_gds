// Buffer one prequantized activation. Weight rows arrive packed back-to-back.
// Pair two raw binary32 rows per existing 64-bit result RAM entry.
module pfl_exact_rows(
    input wire clk,resetn,start, input wire [6:0] blocks, input wire [12:0] rows,
    input wire block_valid, output wire block_ready, input wire [271:0] block_data,
    output wire packed_valid, output wire [11:0] packed_row, output wire [63:0] packed_bits,
    output reg [12:0] completed_rows, output wire done
);
    reg loading_activation;
    reg [5:0] index;
    reg [271:0] activation [0:63];
    wire weight_ready, result_valid;
    wire [31:0] f32;
    reg [31:0] pair_low;
    wire last = {1'b0,index}+7'd1 == blocks;
    assign block_ready = loading_activation || weight_ready;
    wire accept_block = block_ready && block_valid;
    gemma_q8_exact #(.ROW_OVERLAP(0)) dot(
        .clk(clk),.rst(!resetn || start),
        .in_valid(!loading_activation && block_valid),.in_ready(weight_ready),.in_last(last),
        .weight_block(block_data),.activation_block(activation[index]),
        .out_valid(result_valid),.out_ready(1'b1),.out_f32(f32)
    );
    assign done = result_valid && (completed_rows+13'd1==rows);
    assign packed_valid = result_valid && (completed_rows[0] || done);
    assign packed_row = completed_rows[12:1];
    assign packed_bits = completed_rows[0] ? {f32,pair_low} : {32'd0,f32};
    always @(posedge clk) begin
        if (!resetn || start) begin
            loading_activation <= 1;
            index <= 0;
            completed_rows <= 0;
        end else begin
            if (accept_block) begin
                if (loading_activation) activation[index] <= block_data;
                if (last) begin
                    index <= 0;
                    loading_activation <= 0;
                end else index <= index+1'b1;
            end
            if (result_valid) begin
                if (!completed_rows[0]) pair_low <= f32;
                completed_rows <= completed_rows+1'b1;
            end
        end
    end
endmodule
