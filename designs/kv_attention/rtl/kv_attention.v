module kv_attention (
    input wire clk, reset,
    input wire req_valid,
    output wire req_ready,
    input wire [7:0] req_tag,
    input wire [3:0] req_epoch,
    input wire [2:0] req_pages,
    input wire [15:0] req_query,
    input wire page_valid,
    output wire page_ready,
    input wire [7:0] page_tag,
    input wire [3:0] page_epoch, page_mask,
    input wire [1:0] page_index,
    input wire [63:0] page_keys,
    input wire [127:0] page_values,
    output wire out_valid,
    input wire out_ready,
    output reg [7:0] out_tag,
    output reg [3:0] out_epoch,
    output reg [19:0] out_denominator,
    output wire [111:0] out_numerators
);
    localparam IDLE = 3'd0, RECEIVE = 3'd1, SCORE = 3'd2,
               ACCUMULATE = 3'd3, RESULT = 3'd4;
    reg [2:0] state;
    reg [15:0] query;
    reg [2:0] pages_expected, pages_received;
    reg [3:0] seen, mask;
    reg [63:0] keys;
    reg [127:0] values;
    reg [1:0] token, lane;
    reg [3:0] exponent;
    reg signed [27:0] sum [0:3];

    assign req_ready = !reset && state == IDLE;
    assign page_ready = !reset && state == RECEIVE;
    assign out_valid = !reset && state == RESULT;

    wire [15:0] key = keys[16*token +: 16];
    wire signed [9:0] product [0:3];
    genvar n;
    generate for (n = 0; n < 4; n = n + 1) begin : terms
        assign product[n] = $signed(query[4*n +: 4]) * $signed(key[4*n +: 4]);
        assign out_numerators[28*n +: 28] = sum[n];
    end endgenerate
    wire signed [9:0] dot = (product[0] + product[1]) + (product[2] + product[3]);
    wire [3:0] clipped_exponent = dot < -10'sd8 ? 4'd0 :
                                  dot > 10'sd7 ? 4'd15 : dot[3:0] + 4'd8;
    wire [7:0] value = values[32*token + 8*lane +: 8];
    wire signed [27:0] extended_value = {{20{value[7]}}, value};
    wire signed [27:0] contribution = extended_value <<< exponent;

    task advance_token;
        begin
            if (token == 2'd3)
                state <= pages_received == pages_expected ? RESULT : RECEIVE;
            else begin
                token <= token + 2'd1;
                state <= SCORE;
            end
        end
    endtask

    integer i;
    always @(posedge clk) begin
        if (reset) begin
            state <= IDLE;
        end else begin
            case (state)
                IDLE: if (req_valid) begin
                    out_tag <= req_tag;
                    out_epoch <= req_epoch;
                    pages_expected <= req_pages;
                    pages_received <= 0;
                    query <= req_query;
                    seen <= 0;
                    out_denominator <= 0;
                    for (i = 0; i < 4; i = i + 1)
                        sum[i] <= 0;
                    state <= RECEIVE;
                end
                RECEIVE: if (page_valid && page_tag == out_tag && page_epoch == out_epoch
                             && {1'b0, page_index} < pages_expected && !seen[page_index]) begin
                    seen[page_index] <= 1;
                    pages_received <= pages_received + 3'd1;
                    mask <= page_mask;
                    keys <= page_keys;
                    values <= page_values;
                    token <= 0;
                    state <= SCORE;
                end
                SCORE: if (mask[token]) begin
                    exponent <= clipped_exponent;
                    out_denominator <= out_denominator + (20'd1 << clipped_exponent);
                    lane <= 0;
                    state <= ACCUMULATE;
                end else begin
                    advance_token();
                end
                ACCUMULATE: begin
                    sum[lane] <= sum[lane] + contribution;
                    if (lane == 2'd3)
                        advance_token();
                    else
                        lane <= lane + 2'd1;
                end
                RESULT: if (out_ready)
                    state <= IDLE;
                default: state <= IDLE;
            endcase
        end
    end
endmodule
