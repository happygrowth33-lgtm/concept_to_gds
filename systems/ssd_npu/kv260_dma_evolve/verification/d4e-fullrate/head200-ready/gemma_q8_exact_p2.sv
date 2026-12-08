`include "HardFloat_consts.vi"
// Drop-in for gemma_q8_exact: same ports, same results, two cuts for timing.
//
// 1. Term: the integer-to-float result is registered before the multiply, with the block scale
//    delayed one stage to match. Feed-forward, one more pipeline stage.
// 2. Add: the HardFloat adder is cut between its two own halves, addRecFNToRaw and
//    roundRawFNToRecFN, with the raw result registered. The arithmetic is the original modules.
//    Clock A reads the accumulator and the term; clock B writes the rounded sum.
//
// Accumulation order is unchanged. Blocks alternate between the two accumulator banks on every
// accepted block, so two blocks for the same bank are at least two clocks apart, which is exactly
// the read-to-write distance of the two-clock add. One block per clock is still accepted.
// Each of the three reduction steps takes two clocks. A row therefore ends five clocks later.
module gemma_q8_exact_p2 (
    input wire clk, input wire rst,
    input wire in_valid, output wire in_ready, input wire in_last,
    input wire [271:0] weight_block, input wire [271:0] activation_block,
    output wire out_valid, input wire out_ready, output wire [31:0] out_f32
);
    localparam FEED=0, DRAIN=1, RED_PAIRS=2, RED_PAIRS_B=3, RED_HALVES=4, RED_HALVES_B=5,
               RED_ROW=6, RED_ROW_B=7, OUTPUT_ROW=8;
    reg [3:0] state;
    assign in_ready = !rst && state == FEED;
    assign out_valid = !rst && state == OUTPUT_ROW;
    wire take = in_valid && in_ready;
    reg parity;
    reg [5:0] valid_pipe, last_pipe, parity_pipe;

    // Each stage is clock enabled only for accepted work.
    wire [16:0] ws16, xs16;
    wire [32:0] ws32, xs32;
    fNToRecFN #(5,11) wr(weight_block[15:0],ws16);
    fNToRecFN #(5,11) xr(activation_block[15:0],xs16);
    recFNToRecFN #(5,11,8,24) ww(1'b1,ws16,3'b000,ws32,);
    recFNToRecFN #(5,11,8,24) xw(1'b1,xs16,3'b000,xs32,);
    reg [32:0] ws1, xs1, scale2, scale3, scale4;
    wire [32:0] scale;
    mulRecFN #(8,24) scale_mul(1'b1,ws1,xs1,3'b000,scale,);
    reg signed [15:0] prod1[0:31];
    reg signed [17:0] half2[0:7];
    reg signed [18:0] lane3[0:3];
    reg [32:0] int4[0:3], term5[0:3], acc[0:1][0:3], pair_sum[0:3], half_sum[0:1], row_sum;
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
        always @(posedge clk) if (valid_pipe[2]) int4[l] <= integer_f32;
        mulRecFN #(8,24) mul(1'b1,int4[l],scale4,3'b000,product,);
        always @(posedge clk) if (valid_pipe[3]) term5[l] <= product;

        // Four adders handle the steady-state recurrence and the balanced reduction.
        // Clock A: operands to the raw sum.
        wire [32:0] a = state==RED_PAIRS ? acc[l/2][(l%2)*2] :
                        state==RED_HALVES ? pair_sum[(l%2)*2] :
                        state==RED_ROW ? half_sum[0] : acc[parity_pipe[4]][l];
        wire [32:0] b = state==RED_PAIRS ? acc[l/2][(l%2)*2+1] :
                        state==RED_HALVES ? pair_sum[(l%2)*2+1] :
                        state==RED_ROW ? half_sum[1] : term5[l];
        wire raw_invalid, raw_nan, raw_inf, raw_zero, raw_sign;
        wire signed [9:0] raw_exp;
        wire [26:0] raw_sig;
        addRecFNToRaw #(8,24) add_raw(1'b1,1'b0,a,b,3'b000,
            raw_invalid,raw_nan,raw_inf,raw_zero,raw_sign,raw_exp,raw_sig);
        reg q_invalid, q_nan, q_inf, q_zero, q_sign;
        reg signed [9:0] q_exp;
        reg [26:0] q_sig;
        always @(posedge clk)
            if (valid_pipe[4] || state==RED_PAIRS || state==RED_HALVES || state==RED_ROW) begin
                q_invalid <= raw_invalid; q_nan <= raw_nan; q_inf <= raw_inf; q_zero <= raw_zero;
                q_sign <= raw_sign; q_exp <= raw_exp; q_sig <= raw_sig;
            end
        // Clock B: round the registered raw sum.
        wire [32:0] total;
        roundRawFNToRecFN #(8,24,`flRoundOpt_subnormsAlwaysExact) add_round(1'b1,
            q_invalid,1'b0,q_nan,q_inf,q_zero,q_sign,q_exp,q_sig,3'b000,total,);
        always @(posedge clk) begin
            if (rst || (out_valid && out_ready)) begin
                acc[0][l] <= 0;
                acc[1][l] <= 0;
            end else if (valid_pipe[5]) acc[parity_pipe[5]][l] <= total;
            if (state==RED_PAIRS_B) pair_sum[l] <= total;
        end
        if (l<2) always @(posedge clk) if (state==RED_HALVES_B) half_sum[l] <= total;
        if (l==0) always @(posedge clk) if (state==RED_ROW_B) row_sum <= total;
    end

    always @(posedge clk) begin
        if (rst) begin
            state <= FEED;
            parity <= 0;
            valid_pipe <= 0;
            last_pipe <= 0;
            parity_pipe <= 0;
        end else begin
            valid_pipe <= {valid_pipe[4:0],take};
            parity_pipe <= {parity_pipe[4:0],parity};
            last_pipe <= {last_pipe[4:0],take && in_last};
            if (take) begin
                ws1 <= ws32;
                xs1 <= xs32;
                parity <= ~parity;
            end
            if (valid_pipe[0]) scale2 <= scale;
            if (valid_pipe[1]) scale3 <= scale2;
            if (valid_pipe[2]) scale4 <= scale3;
            case (state)
                FEED: if (take && in_last) state <= DRAIN;
                DRAIN: if (valid_pipe[5] && last_pipe[5]) state <= RED_PAIRS;
                RED_PAIRS: state <= RED_PAIRS_B;
                RED_PAIRS_B: state <= RED_HALVES;
                RED_HALVES: state <= RED_HALVES_B;
                RED_HALVES_B: state <= RED_ROW;
                RED_ROW: state <= RED_ROW_B;
                RED_ROW_B: state <= OUTPUT_ROW;
                OUTPUT_ROW: if (out_ready) begin state <= FEED; parity <= 0; end
                default: state <= FEED;
            endcase
        end
    end
endmodule
