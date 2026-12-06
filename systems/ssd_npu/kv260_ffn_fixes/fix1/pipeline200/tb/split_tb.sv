// P200-03 arithmetic check: split product equals the single-stage expression.
module split_tb;
    reg signed [20:0] sum; reg [21:0] man; reg neg;
    wire signed [43:0] magnitude = $signed({{23{sum[20]}}, sum}) * $signed({22'b0, man});
    wire signed [43:0] ref_prod = neg ? -magnitude : magnitude;
    wire signed [11:0] man_lo = {1'b0, man[10:0]};
    wire signed [11:0] man_hi = {1'b0, man[21:11]};
    wire signed [32:0] pa_lo = sum * man_lo;
    wire signed [32:0] pa_hi = sum * man_hi;
    wire signed [43:0] mag = {{11{pa_lo[32]}}, pa_lo} + {pa_hi, 11'b0};
    wire signed [43:0] got = neg ? -mag : mag;
    integer i, a, b, n; reg [20:0] sc [0:7]; reg [21:0] mc [0:7];
    initial begin
        sc[0]=0; sc[1]=1; sc[2]=21'h1fffff; sc[3]=21'h100000; sc[4]=21'h0fffff; sc[5]=21'h080000; sc[6]=21'h180000; sc[7]=21'h100001;
        mc[0]=0; mc[1]=1; mc[2]=22'h3fffff; mc[3]=22'h0007ff; mc[4]=22'h000800; mc[5]=22'h3ff800; mc[6]=22'h3ff001; mc[7]=22'h200000;
        n=0;
        for (a=0;a<8;a=a+1) for (b=0;b<8;b=b+1) for (i=0;i<2;i=i+1) begin
            sum=sc[a]; man=mc[b]; neg=i[0]; #1; n=n+1;
            if (got !== ref_prod) $fatal(1,"corner %h %h %b", sum, man, neg);
        end
        for (i=0;i<2000000;i=i+1) begin
            sum=$random; man=$random; neg=$random; #1; n=n+1;
            if (got !== ref_prod) $fatal(1,"random %h %h %b", sum, man, neg);
        end
        $display("PASS split product cases=%0d", n); $finish;
    end
endmodule
