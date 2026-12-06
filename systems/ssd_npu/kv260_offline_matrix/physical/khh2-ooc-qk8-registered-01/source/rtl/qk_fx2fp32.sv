// Signed fixed point (LSB weight 2^-FRAC) to IEEE-754 binary32,
// round to nearest even, times 2^-SCALE_SHIFT.
//
// The caller guarantees the scaled magnitude is zero or inside the binary32
// normal range, so there is no overflow/underflow/subnormal handling.
// Latency: clog2(W) + 2 edges.
`default_nettype none

module qk_fx2fp32 #(
    parameter W           = 91,   // >= 27
    parameter FRAC        = 48,
    parameter SCALE_SHIFT = 0
) (
    input  wire          clk,
    input  wire          rst,
    input  wire          in_valid,
    input  wire [W-1:0]  in_data,
    output reg           out_valid,
    output reg  [31:0]   out_data
);
    localparam NS  = $clog2(W);
    localparam LZW = NS + 1;

    reg [(NS+1)*W-1:0]   nm;   // magnitude, progressively normalized
    reg [(NS+1)*LZW-1:0] lz;   // leading-zero count so far
    reg [NS:0]           v;
    reg [NS:0]           sg;
    reg [NS:0]           zr;

    always @(posedge clk) begin
        v[0]         <= rst ? 1'b0 : in_valid;
        sg[0]        <= in_data[W-1];
        zr[0]        <= (in_data == {W{1'b0}});
        nm[0 +: W]   <= in_data[W-1] ? (~in_data + {{(W-1){1'b0}}, 1'b1}) : in_data;
        lz[0 +: LZW] <= {LZW{1'b0}};
    end

    genvar g;
    generate
        for (g = 0; g < NS; g = g + 1) begin : g_norm
            localparam S = 1 << (NS - 1 - g);
            wire [W-1:0]   x = nm[g*W +: W];
            wire [LZW-1:0] c = lz[g*LZW +: LZW];
            wire           hit;
            if (S < W) begin : g_hit
                assign hit = (x[W-1 -: S] == {S{1'b0}});
            end else begin : g_nohit
                assign hit = 1'b0;
            end
            always @(posedge clk) begin
                v[g+1]                  <= rst ? 1'b0 : v[g];
                sg[g+1]                 <= sg[g];
                zr[g+1]                 <= zr[g];
                nm[(g+1)*W +: W]        <= hit ? (x << S) : x;
                lz[(g+1)*LZW +: LZW]    <= hit ? (c + S) : c;
            end
        end
    endgenerate

    wire [W-1:0]   nx     = nm[NS*W +: W];
    wire [LZW-1:0] nl     = lz[NS*LZW +: LZW];
    wire [23:0]    mant   = nx[W-1 -: 24];
    wire           guard  = nx[W-25];
    wire           sticky = |nx[W-26:0];
    wire           rnd    = guard & (sticky | mant[0]);
    wire [24:0]    mr     = {1'b0, mant} + {24'd0, rnd};
    // biased exponent of the leading one, plus rounding carry
    wire [10:0]    ex     = (W - 1 - FRAC + 127 - SCALE_SHIFT) - nl + mr[24];

    always @(posedge clk) begin
        out_valid <= rst ? 1'b0 : v[NS];
        out_data  <= zr[NS] ? 32'd0 : {sg[NS], ex[7:0], mr[22:0]};
    end
endmodule

`default_nettype wire
