// Iterative binary32 divider for positive normal operands (or zero numerator).
// Restoring division, one quotient bit per clock, round-to-nearest-even.
// start is accepted only while idle. resetn is synchronous and active low.
module ffn_div (
    input  wire        clk,
    input  wire        resetn,
    input  wire        start,
    input  wire [31:0] a,
    input  wire [31:0] b,
    output reg         done,
    output reg  [31:0] result
);
    reg        busy;
    reg [4:0]  count;
    reg [23:0] divisor;
    reg [23:0] remainder;
    reg [23:0] quotient;   // 23 fraction bits followed by the guard bit
    reg [7:0]  exponent;

    // Pre-normalization: pick the dividend so the leading quotient bit is 1.
    wire [23:0] ma = {1'b1, a[22:0]};
    wire [23:0] mb = {1'b1, b[22:0]};
    wire        ge = (ma >= mb);
    wire [24:0] first_dividend = ge ? {1'b0, ma} : {ma, 1'b0};
    wire [24:0] first_diff = first_dividend - {1'b0, mb};

    // One restoring step.
    wire [24:0] shifted = {remainder, 1'b0};
    wire [25:0] trial = {1'b0, shifted} - {2'b00, divisor};
    wire        qbit = ~trial[25];

    wire        round_up = quotient[0] & ((|remainder) | quotient[1]);
    wire [30:0] rounded = {exponent, quotient[23:1]} + {30'd0, round_up};

    always @(posedge clk) begin
        if (!resetn) begin
            busy      <= 1'b0;
            done      <= 1'b0;
            result    <= 32'd0;
            count     <= 5'd0;
            divisor   <= 24'd0;
            remainder <= 24'd0;
            quotient  <= 24'd0;
            exponent  <= 8'd0;
        end else begin
            done <= 1'b0;
            if (!busy) begin
                if (start) begin
                    if (a[30:23] == 8'd0) begin
                        result <= 32'd0;
                        done   <= 1'b1;
                    end else begin
                        busy      <= 1'b1;
                        count     <= 5'd0;
                        divisor   <= mb;
                        remainder <= first_diff[23:0];
                        quotient  <= 24'd0;
                        // Modulo-256 arithmetic; the final exponent is in range.
                        exponent  <= a[30:23] - b[30:23] + (ge ? 8'd127 : 8'd126);
                    end
                end
            end else if (count != 5'd24) begin
                remainder <= qbit ? trial[23:0] : shifted[23:0];
                quotient  <= {quotient[22:0], qbit};
                count     <= count + 5'd1;
            end else begin
                result <= {1'b0, rounded};
                done   <= 1'b1;
                busy   <= 1'b0;
            end
        end
    end
endmodule
