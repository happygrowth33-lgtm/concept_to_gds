// Candidate filter for the tied Q8_0 output head.
//
// The byte stream carries one quantized activation row (680 bytes plus 8 pad
// bytes) followed by `rows` weight rows of 680 bytes, each row 20 blocks of
// {float16 scale, 32 x int8}. For every weight row the tile computes
//
//     value = sum over blocks of floor(S * Mw * Mx * 2^(Ew + Ex - 10))
//
// where S is the exact 32-lane integer dot product and M * 2^(E - 25) is the
// float16 scale. `value` is signed fixed point with LSB 2^-40. It is at most
// 20 * 2^-40 below the exact real-valued logit. The tile keeps the best
// TOP rows. The exact float32 selection is done by the CPU rerank routine.
module kv_q8_head_tile #(
    parameter TOP = 4
) (
    input  wire         clk,
    input  wire         resetn,
    input  wire         start,
    input  wire [31:0]  rows,
    input  wire [31:0]  row_base,
    input  wire         s_valid,
    output wire         s_ready,
    input  wire [127:0] s_data,
    output reg          busy,
    output reg          done,
    output reg  [TOP-1:0]    top_valid,
    output reg  [TOP*32-1:0] top_index,
    output reg  [TOP*64-1:0] top_value,
    output reg  [1:0]   flags,
    output reg  [31:0]  rows_done,
    output reg  [31:0]  beats_in,
    output reg  [63:0]  checksum
);
    localparam BLOCKS = 5'd20;
    localparam ACT_BEATS = 6'd43;
    localparam IDLE = 2'd0, ACT = 2'd1, WEIGHTS = 2'd2, DRAIN = 2'd3;

    reg [1:0] state;
    reg [31:0] rows_left, base;
    reg [2:0] dot_stage;
    reg blk_valid, sum_valid, prod_valid, term_valid, row_valid;
    wire pipeline_empty = !(blk_valid || dot_stage != 0 || sum_valid || prod_valid ||
                            term_valid || row_valid);

    // ---- byte gearbox: 16-byte beats in, 34-byte blocks out
    reg [511:0] bytes;
    reg [6:0] count;
    reg [5:0] act_beats;
    reg [4:0] block_index;
    wire streaming = state == ACT || state == WEIGHTS;
    wire emit = streaming && count >= 7'd34;
    wire [6:0] count_after = emit ? count - 7'd34 : count;
    wire [511:0] bytes_after = emit ? bytes >> 272 : bytes;
    assign s_ready = streaming && count_after <= 7'd48 &&
                     (state == WEIGHTS || act_beats != ACT_BEATS);
    wire accept = s_valid && s_ready;
    wire last_block = block_index == BLOCKS - 5'd1;

    // ---- activation row, decoded once
    reg [255:0] act_values [0:31];
    reg [17:0]  act_scale [0:31];
    wire [15:0] half = bytes[15:0];
    wire [4:0]  half_exp = half[14:10];
    wire [10:0] half_man = {half_exp != 0, half[9:0]};
    wire [4:0]  half_e = half_exp == 0 ? 5'd1 : half_exp;
    wire        half_special = half_exp == 5'd31;
    // {special, sign, exponent, mantissa}
    wire [17:0] half_decoded = {half_special, half[15], half_e, half_man};

    // ---- stage 0: one weight block with its activation block
    reg         blk_last;
    reg [255:0] blk_weights, blk_act;
    reg [17:0]  blk_wscale, blk_xscale;

    always @(posedge clk) begin
        if (!resetn) begin
            state <= IDLE;
            busy <= 1'b0;
            done <= 1'b0;
            count <= 0;
            act_beats <= 0;
            block_index <= 0;
            blk_valid <= 1'b0;
            beats_in <= 0;
            rows_left <= 0;
            base <= 0;
        end else begin
            done <= 1'b0;
            blk_valid <= 1'b0;
            if (state == IDLE) begin
                if (start) begin
                    state <= ACT;
                    busy <= 1'b1;
                    rows_left <= rows;
                    base <= row_base;
                    count <= 0;
                    bytes <= 0;
                    act_beats <= 0;
                    block_index <= 0;
                    beats_in <= 0;
                end
            end else if (streaming) begin
                bytes <= accept ? bytes_after | ({384'b0, s_data} << {count_after, 3'b000}) : bytes_after;
                count <= accept ? count_after + 7'd16 : count_after;
                if (accept) begin
                    beats_in <= beats_in + 32'd1;
                    if (state == ACT)
                        act_beats <= act_beats + 6'd1;
                end
                if (emit) begin
                    block_index <= last_block ? 5'd0 : block_index + 5'd1;
                    if (state == ACT) begin
                        act_values[block_index] <= bytes[271:16];
                        act_scale[block_index] <= half_decoded;
                        if (last_block) begin
                            // Drop the eight pad bytes of beat 43.
                            count <= 0;
                            bytes <= 0;
                            state <= rows_left == 0 ? DRAIN : WEIGHTS;
                        end
                    end else begin
                        blk_valid <= 1'b1;
                        blk_last <= last_block;
                        blk_weights <= bytes[271:16];
                        blk_wscale <= half_decoded;
                        blk_act <= act_values[block_index];
                        blk_xscale <= act_scale[block_index];
                        if (last_block) begin
                            rows_left <= rows_left - 32'd1;
                            if (rows_left == 32'd1)
                                state <= DRAIN;
                        end
                    end
                end
            end else if (state == DRAIN) begin
                if (pipeline_empty) begin
                    state <= IDLE;
                    busy <= 1'b0;
                    done <= 1'b1;
                end
            end
        end
    end

    // ---- stages 1-3: exact lane sums
    wire [127:0] partials;
    wire dot_valid, dot_ready;
    kv_q8_block dot (
        .clk(clk), .resetn(resetn), .in_valid(blk_valid), .in_ready(dot_ready),
        .weights(blk_weights), .activations(blk_act),
        .out_valid(dot_valid), .out_ready(1'b1), .partials(partials)
    );

    // Scale travels beside the dot product: mantissa product, exponent sum.
    reg [21:0] man [1:3];
    reg [5:0]  expo [1:3];
    reg [2:0]  negative, special, last;
    integer k;
    always @(posedge clk) begin
        man[1] <= blk_wscale[10:0] * blk_xscale[10:0];
        expo[1] <= {1'b0, blk_wscale[15:11]} + {1'b0, blk_xscale[15:11]};
        negative <= {negative[1:0], blk_wscale[16] ^ blk_xscale[16]};
        special <= {special[1:0], blk_wscale[17] | blk_xscale[17]};
        last <= {last[1:0], blk_last};
        for (k = 2; k <= 3; k = k + 1) begin
            man[k] <= man[k-1];
            expo[k] <= expo[k-1];
        end
    end

    // ---- stage 4: block sum
    reg sum_last, sum_negative, sum_special;
    reg signed [20:0] sum;
    reg [21:0] sum_man;
    reg [5:0] sum_expo;
    wire signed [31:0] p0 = partials[31:0], p1 = partials[63:32],
                       p2 = partials[95:64], p3 = partials[127:96];
    wire signed [31:0] block_sum = (p0 + p1) + (p2 + p3);

    // ---- stage 5: scaled product
    reg prod_last, prod_special;
    reg signed [43:0] prod;
    reg [5:0] prod_expo;
    wire signed [43:0] magnitude = $signed({{23{sum[20]}}, sum}) * $signed({22'b0, sum_man});

    // ---- stage 6: align to LSB 2^-40
    reg term_last, term_flag;
    reg signed [63:0] term;
    wire signed [127:0] wide = {{84{prod[43]}}, prod} <<< prod_expo;
    wire term_overflow = wide[127:73] != {55{wide[73]}};

    // ---- stage 7: row accumulator, stage 8: best rows
    reg signed [63:0] acc;
    reg signed [63:0] row_value;
    reg [31:0] row_number;
    wire signed [63:0] acc_next = acc + term;
    wire acc_overflow = (acc[63] == term[63]) && (acc_next[63] != acc[63]);

    reg [TOP-1:0] better;
    integer t;
    always @* begin
        for (t = 0; t < TOP; t = t + 1)
            better[t] = !top_valid[t] || row_value > $signed(top_value[64*t +: 64]);
    end

    always @(posedge clk) begin
        if (!resetn) begin
            dot_stage <= 0;
            sum_valid <= 1'b0;
            prod_valid <= 1'b0;
            term_valid <= 1'b0;
            row_valid <= 1'b0;
            acc <= 0;
            flags <= 0;
            rows_done <= 0;
            checksum <= 0;
            top_valid <= 0;
            row_number <= 0;
        end else begin
            dot_stage <= {dot_stage[1:0], blk_valid};
            sum_valid <= dot_valid;
            sum_last <= last[2];
            sum_negative <= negative[2];
            sum_special <= special[2];
            sum <= block_sum[20:0];
            sum_man <= man[3];
            sum_expo <= expo[3];

            prod_valid <= sum_valid;
            prod_last <= sum_last;
            prod_special <= sum_special;
            prod <= sum_negative ? -magnitude : magnitude;
            prod_expo <= sum_expo;

            term_valid <= prod_valid;
            term_last <= prod_last;
            term <= wide[73:10];
            term_flag <= term_overflow;
            if (prod_valid && prod_special)
                flags[1] <= 1'b1;

            row_valid <= 1'b0;
            if (term_valid) begin
                if (term_flag || acc_overflow)
                    flags[0] <= 1'b1;
                if (term_last) begin
                    acc <= 0;
                    row_valid <= 1'b1;
                    row_value <= acc_next;
                end else begin
                    acc <= acc_next;
                end
            end

            if (row_valid) begin
                rows_done <= rows_done + 32'd1;
                row_number <= row_number + 32'd1;
                checksum <= checksum + row_value;
                // Insert before the first entry that this row beats. Equal
                // values keep the earlier row ahead.
                if (better[0]) begin
                    top_valid[0] <= 1'b1;
                    top_index[31:0] <= base + row_number;
                    top_value[63:0] <= row_value;
                end
                for (t = 1; t < TOP; t = t + 1) begin
                    if (better[t-1]) begin
                        top_valid[t] <= top_valid[t-1];
                        top_index[32*t +: 32] <= top_index[32*(t-1) +: 32];
                        top_value[64*t +: 64] <= top_value[64*(t-1) +: 64];
                    end else if (better[t]) begin
                        top_valid[t] <= 1'b1;
                        top_index[32*t +: 32] <= base + row_number;
                        top_value[64*t +: 64] <= row_value;
                    end
                end
            end

            if (state == IDLE && start) begin
                flags <= 0;
                rows_done <= 0;
                checksum <= 0;
                top_valid <= 0;
                row_number <= 0;
                acc <= 0;
            end
        end
    end
endmodule
