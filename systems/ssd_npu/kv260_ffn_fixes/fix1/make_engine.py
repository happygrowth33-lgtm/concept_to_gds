"""Build rtl/projections.v from the original: new front end, arithmetic copied verbatim.

Kept so the integrator can see that everything from "stages 1-3" on is the
original text. Run from the fix1 directory.
"""
orig = open("orig/rtl/projections.v").read()
head_end = orig.index("    localparam BLOCKS = 5'd20;")
tail_start = orig.index("    // ---- stages 1-3: exact lane sums")
front = r"""    localparam IDLE = 2'd0, RUN = 2'd1, DRAIN = 2'd3;

    reg [1:0] state;
    reg [31:0] rows_left, base;
    reg [2:0] dot_stage;
    reg blk_valid, sum_valid, prod_valid, term_valid, row_valid;
    wire pipeline_empty = !(blk_valid || dot_stage != 0 || sum_valid || prod_valid ||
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

"""
header = orig[:head_end].replace(
    "// Dense Q8_0 streaming projection derived from the archived KHH2 single tile.",
    "// Dense Q8_0 streaming projection derived from the archived KHH2 single tile.\n"
    "// FFN-FIX1 front end: phase-steered gearbox and staged activation store.\n"
    "// Everything from \"stages 1-3\" on is the original text.").replace(
    "    output reg  [31:0]  beats_in\n", "    output reg  [31:0]  beats_in\n")
open("rtl/projections.v", "w").write(header + front + orig[tail_start:])
print("tail bytes copied verbatim:", len(orig) - tail_start)
