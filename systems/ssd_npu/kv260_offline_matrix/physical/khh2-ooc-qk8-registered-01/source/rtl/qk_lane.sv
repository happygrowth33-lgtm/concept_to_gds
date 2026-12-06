// One coordinate product of the QK dot product.
//
// k, q : IEEE-754 binary16 bit patterns.
// term : exact product as two's complement fixed point, LSB weight 2^-48,
//        valid 6 clock edges after k/q are presented.
// nf   : combinational, same cycle as k/q: either operand has exponent 31.
//
// value(x) = (-1)^s * m * 2^(e-25), m = {exp != 0, frac}, e = max(exp, 1)
// product  = (mk * mq) << (ek + eq - 2), in units of 2^-48
`default_nettype none

module qk_lane (
    input  wire        clk,
    input  wire [15:0] k,
    input  wire [15:0] q,
    output wire        nf,
    output reg  [82:0] term
);
    wire [4:0]  k_exp = k[14:10];
    wire [4:0]  q_exp = q[14:10];
    wire [10:0] k_man = {k_exp != 5'd0, k[9:0]};
    wire [10:0] q_man = {q_exp != 5'd0, q[9:0]};
    wire [4:0]  k_eff = (k_exp == 5'd0) ? 5'd1 : k_exp;
    wire [4:0]  q_eff = (q_exp == 5'd0) ? 5'd1 : q_exp;

    assign nf = (k_exp == 5'd31) | (q_exp == 5'd31);

    // L1: decoded operands
    reg [10:0] m_k1, m_q1;
    reg [5:0]  sh1;
    reg        sg1;
    // L2, L3: multiplier and its output register
    reg [21:0] pr2, pr3;
    reg [5:0]  sh2, sh3;
    reg        sg2, sg3;
    // L4: coarse shift (multiples of 8), L5: fine shift (0..7)
    reg [77:0] mag4;
    reg [2:0]  sh4;
    reg        sg4;
    reg [81:0] mag5;
    reg        sg5;

    always @(posedge clk) begin
        m_k1 <= k_man;
        m_q1 <= q_man;
        sh1  <= {1'b0, k_eff} + {1'b0, q_eff} - 6'd2;   // 0..60
        sg1  <= k[15] ^ q[15];

        pr2  <= m_k1 * m_q1;
        sh2  <= sh1;
        sg2  <= sg1;

        pr3  <= pr2;
        sh3  <= sh2;
        sg3  <= sg2;

        mag4 <= {56'd0, pr3} << {sh3[5:3], 3'b000};
        sh4  <= sh3[2:0];
        sg4  <= sg3;

        mag5 <= {4'd0, mag4} << sh4;
        sg5  <= sg4;

        term <= sg5 ? (~{1'b0, mag5} + 83'd1) : {1'b0, mag5};
    end
endmodule

`default_nettype wire
