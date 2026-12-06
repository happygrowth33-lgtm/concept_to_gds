"""Build rtl/projections.v from FIX1 revision 1 by splitting stage 5. Run from pipeline200/."""
s = open("../rtl/projections.v").read()
def rep(old, new):
    global s
    assert s.count(old) == 1, old[:60]
    s = s.replace(old, new)
rep("    reg blk_valid, sum_valid, prod_valid, term_valid, row_valid;\n"
    "    wire pipeline_empty = !(blk_valid || dot_stage != 0 || sum_valid || prod_valid ||",
    "    reg blk_valid, sum_valid, pa_valid, pb_valid, prod_valid, term_valid, row_valid;\n"
    "    wire pipeline_empty = !(blk_valid || dot_stage != 0 || sum_valid || pa_valid || pb_valid || prod_valid ||")
rep("    wire signed [43:0] magnitude = $signed({{23{sum[20]}}, sum}) * $signed({22'b0, sum_man});\n",
    """    // pipeline200: stage 5 is split in three (P200-02).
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
""")
rep("            sum_valid <= 1'b0;\n", "            sum_valid <= 1'b0;\n            pa_valid <= 1'b0;\n            pb_valid <= 1'b0;\n")
rep("""            prod_valid <= sum_valid;
            prod_last <= sum_last;
            prod_special <= sum_special;
            prod <= sum_negative ? -magnitude : magnitude;
            prod_expo <= sum_expo;
""", """            pa_valid <= sum_valid;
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
""")
rep("// FFN-FIX1 front end: phase-steered gearbox and staged activation store.",
    "// FFN-FIX1 front end: phase-steered gearbox and staged activation store.\n// pipeline200 variant: scaled product (stage 5) split into three stages.")
open("rtl/projections.v", "w").write(s)
print("written")
