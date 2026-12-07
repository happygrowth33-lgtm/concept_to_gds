// Binary32 / binary16 / fixed-point helpers. Include inside a module body.
// All rounding is round-to-nearest, ties-to-even (RNE).

// Signed Q23.40 integer (x * 2^-40) to binary32.
function automatic [31:0] q40_fp(input signed [63:0] x);
    reg [63:0] n;
    reg [5:0] e;
    reg [7:0] biased;
    reg [30:0] body;
    reg up;
    begin
        // Two's-complement magnitude; int64 minimum maps to 2^63 unsigned.
        n = x[63] ? (~$unsigned(x) + 64'd1) : $unsigned(x);
        e = 6'd63;
        // Left-normalize so that a nonzero magnitude has n[63] set.
        if (n[63:32] == 32'd0) begin n = {n[31:0], 32'd0}; e = e - 6'd32; end
        if (n[63:48] == 16'd0) begin n = {n[47:0], 16'd0}; e = e - 6'd16; end
        if (n[63:56] == 8'd0)  begin n = {n[55:0], 8'd0};  e = e - 6'd8;  end
        if (n[63:60] == 4'd0)  begin n = {n[59:0], 4'd0};  e = e - 6'd4;  end
        if (n[63:62] == 2'd0)  begin n = {n[61:0], 2'd0};  e = e - 6'd2;  end
        if (n[63] == 1'b0)     begin n = {n[62:0], 1'b0};  e = e - 6'd1;  end
        // Biased exponent is (e - 40) + 127.
        biased = {2'b00, e} + 8'd87;
        up = n[39] & ((|n[38:0]) | n[40]);
        body = {biased, n[62:40]} + {30'd0, up};
        if (x == 64'sd0)
            q40_fp = 32'd0;
        else
            q40_fp = {x[63], body};
    end
endfunction

// Binary32 (normal or zero) to binary16, with subnormals and overflow.
function automatic [15:0] fp_half(input [31:0] x);
    reg [7:0] ex;
    reg [7:0] hexp;
    reg [7:0] distance;
    reg [4:0] sh;
    reg [24:0] sig;
    reg [24:0] q;
    reg [24:0] rem;
    reg [24:0] halfway;
    reg [14:0] body;
    reg up;
    begin
        ex = x[30:23];
        hexp = ex - 8'd112;
        distance = 8'd126 - ex;
        sh = distance[4:0];
        sig = {1'b0, 1'b1, x[22:0]};
        q = 25'd0;
        rem = 25'd0;
        halfway = 25'd0;
        body = 15'd0;
        up = 1'b0;
        if (ex >= 8'd143) begin
            body = 15'h7c00;
        end else if (ex >= 8'd113) begin
            up = x[12] & ((|x[11:0]) | x[13]);
            // A rounding carry moves into the exponent, including to infinity.
            body = {hexp[4:0], x[22:13]} + {14'd0, up};
        end else if (ex >= 8'd102) begin
            // Subnormal result in units of 2^-24; sh is in 14..24.
            q = sig >> sh;
            rem = sig & ((25'd1 << sh) - 25'd1);
            halfway = 25'd1 << (sh - 5'd1);
            up = (rem > halfway) | ((rem == halfway) & q[0]);
            body = q[14:0] + {14'd0, up};
        end
        fp_half = {x[31], body};
    end
endfunction

// Binary16 to binary32 (exact), including subnormals.
function automatic [31:0] half_fp(input [15:0] x);
    reg [9:0] m;
    reg [7:0] e;
    begin
        m = x[9:0];
        e = 8'd112;
        if (m[9:2] == 8'd0) begin m = {m[1:0], 8'd0}; e = e - 8'd8; end
        if (m[9:6] == 4'd0) begin m = {m[5:0], 4'd0}; e = e - 8'd4; end
        if (m[9:8] == 2'd0) begin m = {m[7:0], 2'd0}; e = e - 8'd2; end
        if (m[9] == 1'b0)   begin m = {m[8:0], 1'b0}; e = e - 8'd1; end
        if (x[14:10] == 5'h1f)
            half_fp = {x[15], 8'hff, x[9:0], 13'd0};
        else if (x[14:10] != 5'd0)
            half_fp = {x[15], {3'd0, x[14:10]} + 8'd112, x[9:0], 13'd0};
        else if (x[9:0] != 10'd0)
            half_fp = {x[15], e, m[8:0], 14'd0};
        else
            half_fp = {x[15], 31'd0};
    end
endfunction

// Binary32 multiply for normal or signed-zero operands.
function automatic [31:0] fp_mul(input [31:0] a, input [31:0] b);
    reg [23:0] ma;
    reg [23:0] mb;
    reg [47:0] p;
    reg signed [10:0] ex;
    reg [22:0] frac;
    reg [30:0] body;
    reg guard;
    reg sticky;
    reg up;
    begin
        ma = {1'b1, a[22:0]};
        mb = {1'b1, b[22:0]};
        p = {24'd0, ma} * {24'd0, mb};
        ex = $signed({3'b000, a[30:23]}) + $signed({3'b000, b[30:23]}) - 11'sd127;
        if (p[47]) begin
            ex = ex + 11'sd1;
            frac = p[46:24];
            guard = p[23];
            sticky = |p[22:0];
        end else begin
            frac = p[45:23];
            guard = p[22];
            sticky = |p[21:0];
        end
        up = guard & (sticky | frac[0]);
        body = {ex[7:0], frac} + {30'd0, up};
        if ((a[30:23] == 8'd0) || (b[30:23] == 8'd0) || (ex < 11'sd0))
            fp_mul = {a[31] ^ b[31], 31'd0};
        else if (ex >= 11'sd255)
            fp_mul = {a[31] ^ b[31], 8'hff, 23'd0};
        else if (body[30:23] == 8'd0)
            fp_mul = {a[31] ^ b[31], 31'd0};
        else
            fp_mul = {a[31] ^ b[31], body};
    end
endfunction

// Binary32 with magnitude at most 127.0001 to a signed byte.
function automatic [7:0] fp_code(input [31:0] x);
    reg [7:0] ex;
    reg [7:0] distance;
    reg [4:0] sh;
    reg [24:0] sig;
    reg [24:0] q;
    reg [24:0] rem;
    reg [24:0] halfway;
    reg [7:0] mag;
    reg up;
    begin
        ex = x[30:23];
        distance = 8'd150 - ex;
        sh = distance[4:0];
        sig = {1'b0, 1'b1, x[22:0]};
        q = 25'd0;
        rem = 25'd0;
        halfway = 25'd0;
        mag = 8'd0;
        up = 1'b0;
        if (ex >= 8'd134) begin
            // Outside the stated domain: saturate.
            mag = 8'd127;
        end else if (ex >= 8'd126) begin
            // sh is in 17..24.
            q = sig >> sh;
            rem = sig & ((25'd1 << sh) - 25'd1);
            halfway = 25'd1 << (sh - 5'd1);
            up = (rem > halfway) | ((rem == halfway) & q[0]);
            mag = q[7:0] + {7'd0, up};
        end
        fp_code = x[31] ? (~mag + 8'd1) : mag;
    end
endfunction
