// Dense Q8_0 streaming projection derived from the archived KHH2 single tile.
// Each accepted 640-element weight row produces a signed Q24.40 value.
// A downstream consumer must accept every m_valid cycle.
module projections (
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
    output wire         m_valid,
    output wire [31:0]  m_index,
    output wire signed [63:0] m_value,
    output reg  [1:0]   flags,
    output reg  [31:0]  rows_done,
    output reg  [31:0]  beats_in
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

    // Two preceding beats plus the most recent accepted beat span every
    // 34-byte block. Eight blocks repeat after exactly seventeen beats.
    reg [127:0] oldest, middle, newest;
    reg [16:0] beat_phase;
    reg [7:0] complete;
    reg [5:0] act_beats;
    reg [4:0] block_index;
    wire streaming = state == ACT || state == WEIGHTS;
    wire last_block = block_index == BLOCKS - 5'd1;
    wire emit = streaming && |complete;
    // The registered complete vector denotes a block whose last beat has
    // already transferred. At the final weight block, exclude subsequent
    // descriptor data during this one emission cycle before DRAIN.
    wire final_weight_pending = rows_left == 32'd1 && last_block && |complete;
    assign s_ready = (state == ACT && act_beats != ACT_BEATS) ||
                     (state == WEIGHTS && !final_weight_pending);
    wire accept = s_valid && s_ready;
    wire [383:0] window = {newest, middle, oldest};

    // A completed block starts at halfword offset 0..7 in the oldest beat.
    // The taps are constants. Only a one-hot phase controls the output mux.
    wire [271:0] block;
    genvar bit_number;
    generate for (bit_number = 0; bit_number < 272; bit_number = bit_number+1) begin : slice_bit
        wire [7:0] selected;
        genvar offset;
        for (offset = 0; offset < 8; offset = offset+1) begin : tap
            assign selected[offset] = complete[offset] && window[16*offset + bit_number];
        end
        assign block[bit_number] = |selected;
    end endgenerate

    // ---- activation row, decoded once
    reg [255:0] act_values [0:31];
    reg [17:0]  act_scale [0:31];
    wire [15:0] half = block[15:0];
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
            beat_phase <= 17'b1;
            complete <= 0;
            act_beats <= 0;
            block_index <= 0;
            blk_valid <= 1'b0;
            beats_in <= 0;
            rows_left <= 0;
            base <= 0;
        end else begin
            done <= 1'b0;
            blk_valid <= 1'b0;
            complete <= 0;
            if (state == IDLE) begin
                if (start) begin
                    state <= ACT;
                    busy <= 1'b1;
                    rows_left <= rows;
                    base <= row_base;
                    beat_phase <= 17'b1;
                    act_beats <= 0;
                    block_index <= 0;
                    beats_in <= 0;
                end
            end else if (streaming) begin
                if (accept) begin
                    oldest <= middle;
                    middle <= newest;
                    newest <= s_data;
                    beat_phase <= {beat_phase[15:0],beat_phase[16]};
                    complete <= {beat_phase[16],beat_phase[14],beat_phase[12],beat_phase[10],
                                 beat_phase[8],beat_phase[6],beat_phase[4],beat_phase[2]};
                    beats_in <= beats_in + 32'd1;
                    if (state == ACT)
                        act_beats <= act_beats + 6'd1;
                end
                if (emit) begin
                    block_index <= last_block ? 5'd0 : block_index + 5'd1;
                    if (state == ACT) begin
                        act_values[block_index] <= block[271:16];
                        act_scale[block_index] <= half_decoded;
                        if (last_block) begin
                            // Drop the eight pad bytes of beat 43.
                            beat_phase <= 17'b1;
                            state <= rows_left == 0 ? DRAIN : WEIGHTS;
                        end
                    end else begin
                        blk_valid <= 1'b1;
                        blk_last <= last_block;
                        blk_weights <= block[271:16];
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

    // ---- stage 7: row accumulator, stage 8: dense row output
    reg signed [63:0] acc;
    reg signed [63:0] row_value;
    reg [31:0] row_number;
    wire signed [63:0] acc_next = acc + term;
    wire acc_overflow = (acc[63] == term[63]) && (acc_next[63] != acc[63]);

    assign m_valid = row_valid;
    assign m_index = base + row_number;
    assign m_value = row_value;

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
            end

            if (state == IDLE && start) begin
                flags <= 0;
                rows_done <= 0;
                row_number <= 0;
                acc <= 0;
            end
        end
    end
endmodule
