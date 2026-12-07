// One finite recoded-binary64 multiplier. All nonzero internal results are
// binary64 normals. Significands use 26-bit and 17-bit limbs to match DSP48E2.
// Launch at edge n, output stable after edge n+5. Each stage can accept a pair.
module exp_folded_mul(input clk,ce,input [64:0] a,b,output reg [64:0] result);
    reg [52:0] ma,mb;
    reg [11:0] ex[0:4];
    reg [1:0] sz[0:4]; // sign, zero
    integer t;
    always @(posedge clk) if(ce) begin
        ma<={1'b1,a[51:0]}; mb<={1'b1,b[51:0]};
        ex[0]<=a[63:52]+b[63:52]-12'd2048;
        sz[0]<={a[64]^b[64],(a[63:61]==0 || b[63:61]==0)};
        for(t=1;t<5;t=t+1) begin ex[t]<=ex[t-1]; sz[t]<=sz[t-1]; end
    end
    wire [105:0] pp[0:11];
    genvar i,j;
    generate for(i=0;i<3;i=i+1) begin: a_limb
        for(j=0;j<4;j=j+1) begin: b_limb
            localparam AW=(i==2)?1:26, BW=(j==3)?2:17;
            reg [AW+BW-1:0] partial;
            always @(posedge clk) if(ce)
                partial<=ma[26*i+:AW]*mb[17*j+:BW];
            assign pp[4*i+j]= { {(106-AW-BW){1'b0}},partial } << (26*i+17*j);
        end
    end endgenerate
    function [105:0] carry(input [105:0] x,y,z);
        carry=((x&y)|(x&z)|(y&z))<<1;
    endfunction
    wire [105:0] a8[0:7];
    generate for(i=0;i<4;i=i+1) begin: first
        assign a8[2*i]=pp[3*i]^pp[3*i+1]^pp[3*i+2];
        assign a8[2*i+1]=carry(pp[3*i],pp[3*i+1],pp[3*i+2]);
    end endgenerate
    reg [105:0] b6[0:5];
    generate for(i=0;i<2;i=i+1) begin: second
        always @(posedge clk) if(ce) begin
            b6[2*i]<=a8[3*i]^a8[3*i+1]^a8[3*i+2];
            b6[2*i+1]<=carry(a8[3*i],a8[3*i+1],a8[3*i+2]);
        end
    end endgenerate
    always @(posedge clk) if(ce) begin b6[4]<=a8[6]; b6[5]<=a8[7]; end
    wire [105:0] c4[0:3];
    generate for(i=0;i<2;i=i+1) begin: third
        assign c4[2*i]=b6[3*i]^b6[3*i+1]^b6[3*i+2];
        assign c4[2*i+1]=carry(b6[3*i],b6[3*i+1],b6[3*i+2]);
    end endgenerate
    wire [105:0] s3=c4[0]^c4[1]^c4[2], c3=carry(c4[0],c4[1],c4[2]);
    reg [105:0] last_sum,last_carry,product;
    always @(posedge clk) if(ce) begin
        last_sum<=s3^c3^c4[3]; last_carry<=carry(s3,c3,c4[3]);
        product<=last_sum+last_carry;
    end
    wire high=product[105];
    wire [52:0] sig=high ? product[105:53] : product[104:52];
    wire guard_bit=high ? product[52] : product[51];
    wire sticky=(|product[50:0]) || (high && product[51]);
    wire [53:0] rounded={1'b0,sig}+(guard_bit && (sticky || sig[0]));
    wire [11:0] ex_out=ex[4]+high+rounded[53];
    always @(posedge clk) if(ce)
        result<=sz[4][0] ? {sz[4][1],64'b0} : {sz[4][1],ex_out,rounded[51:0]};
endmodule
