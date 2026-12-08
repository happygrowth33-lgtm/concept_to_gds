// Private two-position derivative of gemma_q8_exact; integer and HardFloat stages stay shared.
module op16_context_dot (
    input wire clk, input wire rst,
    input wire in_valid, output wire in_ready, input wire in_last, input wire in_position,
    input wire [271:0] weight_block, input wire [271:0] activation_block,
    output reg out_position, output wire out_valid, input wire out_ready, output wire [31:0] out_f32
);
    localparam FEED=0, DRAIN=1, RED_PAIRS=2, RED_HALVES=3, RED_ROW=4, OUTPUT_ROW=5;
    reg [2:0] state;
    assign in_ready = !rst && state == FEED;
    assign out_valid = !rst && state == OUTPUT_ROW;
    wire take = in_valid && in_ready;
    reg parity;
    reg [3:0] position_pipe;
    reg [3:0] valid_pipe, last_pipe, parity_pipe;

    // Each stage is clock enabled only for accepted work.
    wire [16:0] ws16, xs16;
    wire [32:0] ws32, xs32;
    fNToRecFN #(5,11) wr(weight_block[15:0],ws16);
    fNToRecFN #(5,11) xr(activation_block[15:0],xs16);
    recFNToRecFN #(5,11,8,24) ww(1'b1,ws16,3'b000,ws32,);
    recFNToRecFN #(5,11,8,24) xw(1'b1,xs16,3'b000,xs32,);
    reg [32:0] ws1, xs1, scale2, scale3;
    wire [32:0] scale;
    mulRecFN #(8,24) scale_mul(1'b1,ws1,xs1,3'b000,scale,);
    reg signed [15:0] prod1[0:31];
    reg signed [17:0] half2[0:7];
    reg signed [18:0] lane3[0:3];
    reg [32:0] term4[0:3], acc[0:1][0:1][0:3], pair_sum[0:3], half_sum[0:1], row_sum;
    recFNToFN #(8,24) encode_result(row_sum,out_f32);

    genvar i, l, h;
    for (i=0; i<32; i=i+1) begin: products
        wire signed [7:0] w = weight_block[16+i*8 +: 8];
        wire signed [7:0] x = activation_block[16+i*8 +: 8];
        always @(posedge clk) if (take) prod1[i] <= w*x;
    end
    for (l=0; l<4; l=l+1) begin: lanes
        for (h=0; h<2; h=h+1) begin: halves
            localparam I=16*h+2*l;
            always @(posedge clk) if (valid_pipe[0])
                half2[2*l+h] <= prod1[I]+prod1[I+1]+prod1[I+8]+prod1[I+9];
        end
        always @(posedge clk) if (valid_pipe[1]) lane3[l] <= half2[2*l]+half2[2*l+1];
        wire [32:0] integer_f32, product;
        iNToRecFN #(19,8,24) cvt(1'b1,1'b1,lane3[l],3'b000,integer_f32,);
        mulRecFN #(8,24) mul(1'b1,integer_f32,scale3,3'b000,product,);
        always @(posedge clk) if (valid_pipe[2]) term4[l] <= product;

        // Four adders handle the steady-state recurrence and the balanced reduction.
        wire [32:0] a = state==RED_PAIRS ? acc[out_position][l/2][(l%2)*2] :
                        state==RED_HALVES ? pair_sum[(l%2)*2] :
                        state==RED_ROW ? half_sum[0] : acc[position_pipe[3]][parity_pipe[3]][l];
        wire [32:0] b = state==RED_PAIRS ? acc[out_position][l/2][(l%2)*2+1] :
                        state==RED_HALVES ? pair_sum[(l%2)*2+1] :
                        state==RED_ROW ? half_sum[1] : term4[l];
        wire [32:0] total;
        addRecFN #(8,24) add(1'b1,1'b0,a,b,3'b000,total,);
        always @(posedge clk) begin
            if (rst) begin
                acc[0][0][l] <= 0;
                acc[0][1][l] <= 0;
                acc[1][0][l] <= 0;
                acc[1][1][l] <= 0;
            end else if (out_valid && out_ready) begin
                acc[out_position][0][l] <= 0;
                acc[out_position][1][l] <= 0;
            end else if (valid_pipe[3]) acc[position_pipe[3]][parity_pipe[3]][l] <= total;
            if (state==RED_PAIRS) pair_sum[l] <= total;
        end
        if (l<2) always @(posedge clk) if (state==RED_HALVES) half_sum[l] <= total;
        if (l==0) always @(posedge clk) if (state==RED_ROW) row_sum <= total;
    end

    always @(posedge clk) begin
        if (rst) begin
            state <= FEED;
            parity <= 0;
            valid_pipe <= 0;
            last_pipe <= 0;
            parity_pipe <= 0;
            position_pipe <= 0;
            out_position <= 0;
        end else begin
            valid_pipe <= {valid_pipe[2:0],take};
            position_pipe <= {position_pipe[2:0],in_position};
            parity_pipe <= {parity_pipe[2:0],parity};
            last_pipe <= {last_pipe[2:0],take && in_last};
            if (take) begin
                ws1 <= ws32;
                xs1 <= xs32;
                if (in_position) parity <= ~parity;
            end
            if (valid_pipe[0]) scale2 <= scale;
            if (valid_pipe[1]) scale3 <= scale2;
            case (state)
                FEED: if (take && in_last) state <= DRAIN;
                DRAIN: if (valid_pipe[3] && last_pipe[3]) state <= RED_PAIRS;
                RED_PAIRS: state <= RED_HALVES;
                RED_HALVES: state <= RED_ROW;
                RED_ROW: state <= OUTPUT_ROW;
                OUTPUT_ROW: if (out_ready) begin
                    out_position <= ~out_position;
                    if (out_position) begin state <= FEED; parity <= 0; end
                    else state <= RED_PAIRS;
                end
                default: state <= FEED;
            endcase
        end
    end
endmodule
