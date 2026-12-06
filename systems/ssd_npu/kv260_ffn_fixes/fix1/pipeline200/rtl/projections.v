// Dense Q8_0 streaming projection derived from the archived KHH2 single tile.
// FFN-FIX1 front end: phase-steered gearbox and staged activation store.
// pipeline200 variant: scaled product (stage 5) split into three stages.
// Everything from "stages 1-3" on is the original text.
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
    localparam IDLE = 2'd0, RUN = 2'd1, DRAIN = 2'd3;

    reg [1:0] state;
    reg [31:0] rows_left, base;
    reg [2:0] dot_stage;
    reg blk_valid, sum_valid, pa_valid, pb_valid, prod_valid, term_valid, row_valid;
    wire pipeline_empty = !(blk_valid || dot_stage != 0 || sum_valid || pa_valid || pb_valid || prod_valid ||
                            term_valid || row_valid);
    wire launch = state == IDLE && start;

    // ---- byte gearbox: 16-byte beats in, 34-byte blocks out (FIX1-05, FIX1-06)
    wire         g_valid, g_act, g_last;
    wire [271:0] g_block;
    wire [4:0]   g_index;
    wire [31:0]  g_beats;
    ffn_gearbox34 gearbox (
        .clk(clk), .resetn(resetn), .start(launch), .rows(rows),
        .s_valid(s_valid), .s_ready(s_ready), .s_data(s_data),
        .out_valid(g_valid), .out_block(g_block), .out_index(g_index),
        .out_act(g_act), .out_last(g_last), .beats_in(g_beats)
    );
    always @* beats_in = g_beats;

    wire [15:0] half = g_block[15:0];
    wire [4:0]  half_exp = half[14:10];
    wire [10:0] half_man = {half_exp != 0, half[9:0]};
    wire [4:0]  half_e = half_exp == 0 ? 5'd1 : half_exp;
    wire        half_special = half_exp == 5'd31;
    // {special, sign, exponent, mantissa}
    wire [17:0] half_decoded = {half_special, half[15], half_e, half_man};

    // ---- activation row, decoded once (FIX1-07)
    // g_index is a flip-flop and is the read address. The write side has its
    // own register stage that drives nothing but the memory.
    wire [273:0] act_read;
    reg          aw_enable;
    reg  [4:0]   aw_index;
    reg  [273:0] aw_data;
    ffn_act_store store (
        .clk(clk), .write(aw_enable), .write_index(aw_index), .write_data(aw_data),
        .read_index(g_index), .read_data(act_read)
    );

    // ---- stage 0: one weight block with its activation block
    reg         blk_last, blk_is_act;
    reg [4:0]   blk_index;
    reg [255:0] blk_weights, blk_act;
    reg [17:0]  blk_wscale, blk_xscale;

    always @(posedge clk) begin
        // Data registers load every cycle. Validity travels separately.
        blk_last    <= g_last;
        blk_index   <= g_index;
        blk_weights <= g_block[271:16];
        blk_wscale  <= half_decoded;
        blk_act     <= act_read[255:0];
        blk_xscale  <= act_read[273:256];
        aw_index    <= blk_index;
        aw_data     <= {blk_wscale, blk_weights};
        if (!resetn) begin
            state <= IDLE;
            busy <= 1'b0;
            done <= 1'b0;
            blk_valid <= 1'b0;
            blk_is_act <= 1'b0;
            aw_enable <= 1'b0;
            rows_left <= 0;
            base <= 0;
        end else begin
            done <= 1'b0;
            blk_valid <= g_valid && !g_act;
            blk_is_act <= g_valid && g_act;
            aw_enable <= blk_is_act;
            if (state == IDLE) begin
                if (start) begin
                    state <= RUN;
                    busy <= 1'b1;
                    rows_left <= rows;
                    base <= row_base;
                end
            end else if (state == RUN) begin
                if (g_valid && g_last) begin
                    if (g_act) begin
                        if (rows_left == 0)
                            state <= DRAIN;
                    end else begin
                        rows_left <= rows_left - 32'd1;
                        if (rows_left == 32'd1)
                            state <= DRAIN;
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
    // pipeline200: stage 5 is split in three (P200-02).
    // 5a: partial products with the low and high 11 bits of the mantissa product.
    reg pa_last, pa_negative, pa_special;
    reg [5:0] pa_expo;
    reg signed [32:0] pa_lo, pa_hi;
    wire signed [11:0] man_lo = {1'b0, sum_man[10:0]};
    wire signed [11:0] man_hi = {1'b0, sum_man[21:11]};
    // 5b: exact sum, s * m = (s * hi) * 2^11 + s * lo.
    reg pb_last, pb_negative, pb_special;
    reg [5:0] pb_expo;
    reg signed [43:0] pb_mag;
    wire signed [43:0] pa_lo_wide = {{11{pa_lo[32]}}, pa_lo};
    wire signed [43:0] pa_hi_wide = {pa_hi, 11'b0};
    // 5c: negate and select into prod, below.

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
            pa_valid <= 1'b0;
            pb_valid <= 1'b0;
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

            pa_valid <= sum_valid;
            pa_last <= sum_last;
            pa_negative <= sum_negative;
            pa_special <= sum_special;
            pa_expo <= sum_expo;
            pa_lo <= sum * man_lo;
            pa_hi <= sum * man_hi;

            pb_valid <= pa_valid;
            pb_last <= pa_last;
            pb_negative <= pa_negative;
            pb_special <= pa_special;
            pb_expo <= pa_expo;
            pb_mag <= pa_lo_wide + pa_hi_wide;

            prod_valid <= pb_valid;
            prod_last <= pb_last;
            prod_special <= pb_special;
            prod <= pb_negative ? -pb_mag : pb_mag;
            prod_expo <= pb_expo;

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
