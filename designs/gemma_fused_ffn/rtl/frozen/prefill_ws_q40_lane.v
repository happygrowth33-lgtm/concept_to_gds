`timescale 1ns / 1ps
`default_nettype none

// Exact Q24.40 per-token dot-product + FP16 scale-product + floor-shift + row-accumulator
// datapath matching offline-matrix/projections/rtl/projections.v bit-for-bit.
module prefill_ws_q40_lane (
    input  wire               clk,
    input  wire               resetn,
    input  wire               clear_state,
    input  wire               in_valid,
    input  wire               in_last,
    input  wire [31:0]        in_row_idx,
    input  wire [5:0]         in_tok_idx,
    input  wire [255:0]       weights,
    input  wire [17:0]        wscale,
    input  wire [255:0]       activations,
    input  wire [17:0]        xscale,
    output reg                m_valid,
    output reg  [31:0]        m_row_idx,
    output reg  [5:0]         m_tok_idx,
    output reg  signed [63:0] m_value,
    output reg  [1:0]         flags,
    output wire               pipe_busy
);
    wire [127:0] partials;
    wire         dot_valid;
    wire         dot_ready;

    pfl_q8_block dot (
        .clk        (clk),
        .resetn     (resetn),
        .in_valid   (in_valid),
        .in_ready   (dot_ready),
        .weights    (weights),
        .activations(activations),
        .out_valid  (dot_valid),
        .out_ready  (1'b1),
        .partials   (partials)
    );

    reg [2:0]  dot_stage;
    reg [21:0] man      [1:3];
    reg [5:0]  expo     [1:3];
    reg [2:0]  negative;
    reg [2:0]  special;
    reg [2:0]  last;
    reg [31:0] row_pipe [1:3];
    reg [5:0]  tok_pipe [1:3];
    integer k;

    always @(posedge clk) begin
        man[1]      <= wscale[10:0] * xscale[10:0];
        expo[1]     <= {1'b0, wscale[15:11]} + {1'b0, xscale[15:11]};
        negative    <= {negative[1:0], wscale[16] ^ xscale[16]};
        special     <= {special[1:0], wscale[17] | xscale[17]};
        last        <= {last[1:0], in_last};
        row_pipe[1] <= in_row_idx;
        tok_pipe[1] <= in_tok_idx;
        for (k = 2; k <= 3; k = k + 1) begin
            man[k]      <= man[k - 1];
            expo[k]     <= expo[k - 1];
            row_pipe[k] <= row_pipe[k - 1];
            tok_pipe[k] <= tok_pipe[k - 1];
        end
    end

    // Stage 4: block sum
    reg               sum_valid, sum_last, sum_negative, sum_special;
    reg signed [20:0] sum;
    reg [21:0]        sum_man;
    reg [5:0]         sum_expo;
    reg [31:0]        sum_row;
    reg [5:0]         sum_tok;

    wire signed [31:0] p0 = partials[31:0];
    wire signed [31:0] p1 = partials[63:32];
    wire signed [31:0] p2 = partials[95:64];
    wire signed [31:0] p3 = partials[127:96];
    wire signed [31:0] block_sum = (p0 + p1) + (p2 + p3);

    // Stage 5: scaled product
    reg               prod_valid, prod_last, prod_special;
    reg signed [43:0] prod;
    reg [5:0]         prod_expo;
    reg [31:0]        prod_row;
    reg [5:0]         prod_tok;
    wire signed [43:0] magnitude = $signed({{23{sum[20]}}, sum}) * $signed({22'b0, sum_man});

    // Stage 6: align to LSB 2^-40 (floor toward -infinity via arithmetic slice [73:10])
    reg               term_valid, term_last, term_flag;
    reg signed [63:0] term;
    reg [31:0]        term_row;
    reg [5:0]         term_tok;
    wire signed [127:0] wide = {{84{prod[43]}}, prod} <<< prod_expo;
    wire                term_overflow = (wide[127:73] != {55{wide[73]}});

    // Stage 7-8: row accumulator & dense (row, tok) output
    reg signed [63:0] acc;
    wire signed [63:0] acc_next = acc + term;
    wire               acc_overflow = (acc[63] == term[63]) && (acc_next[63] != acc[63]);

    assign pipe_busy = (dot_stage != 3'b000) || sum_valid || prod_valid || term_valid || m_valid;

    wire _unused_ok = &{1'b0, dot_ready, block_sum[31:21], wide[9:0]};

    always @(posedge clk) begin
        if (!resetn) begin
            dot_stage  <= 3'b000;
            sum_valid  <= 1'b0;
            prod_valid <= 1'b0;
            term_valid <= 1'b0;
            m_valid    <= 1'b0;
            m_row_idx  <= 32'd0;
            m_tok_idx  <= 6'd0;
            m_value    <= 64'sd0;
            acc        <= 64'sd0;
            flags      <= 2'b00;
            sum_last     <= 1'b0;
            sum_negative <= 1'b0;
            sum_special  <= 1'b0;
            sum          <= 21'sd0;
            sum_man      <= 22'd0;
            sum_expo     <= 6'd0;
            sum_row      <= 32'd0;
            sum_tok      <= 6'd0;
            prod_last    <= 1'b0;
            prod_special <= 1'b0;
            prod         <= 44'sd0;
            prod_expo    <= 6'd0;
            prod_row     <= 32'd0;
            prod_tok     <= 6'd0;
            term_last    <= 1'b0;
            term_flag    <= 1'b0;
            term         <= 64'sd0;
            term_row     <= 32'd0;
            term_tok     <= 6'd0;
        end else begin
            if (clear_state) begin
                flags <= 2'b00;
                acc   <= 64'sd0;
            end

            dot_stage    <= {dot_stage[1:0], in_valid};
            sum_valid    <= dot_valid;
            sum_last     <= last[2];
            sum_negative <= negative[2];
            sum_special  <= special[2];
            sum          <= block_sum[20:0];
            sum_man      <= man[3];
            sum_expo     <= expo[3];
            sum_row      <= row_pipe[3];
            sum_tok      <= tok_pipe[3];

            prod_valid   <= sum_valid;
            prod_last    <= sum_last;
            prod_special <= sum_special;
            prod         <= sum_negative ? -magnitude : magnitude;
            prod_expo    <= sum_expo;
            prod_row     <= sum_row;
            prod_tok     <= sum_tok;

            term_valid   <= prod_valid;
            term_last    <= prod_last;
            term         <= wide[73:10];
            term_flag    <= term_overflow;
            term_row     <= prod_row;
            term_tok     <= prod_tok;
            if (prod_valid && prod_special)
                flags[1] <= 1'b1;

            m_valid <= 1'b0;
            if (term_valid) begin
                if (term_flag || acc_overflow)
                    flags[0] <= 1'b1;
                if (term_last) begin
                    acc       <= 64'sd0;
                    m_valid   <= 1'b1;
                    m_row_idx <= term_row;
                    m_tok_idx <= term_tok;
                    m_value   <= acc_next;
                end else begin
                    acc <= acc_next;
                end
            end
        end
    end
endmodule

`default_nettype wire
